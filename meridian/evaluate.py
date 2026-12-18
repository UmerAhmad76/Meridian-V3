"""Global time holdout with validation-only selection and final test reporting."""

import hashlib
import json
from collections import defaultdict

import numpy as np

from meridian.model import WEIGHT, D, encode, fit, profile


def snapshot(c):
    items = {
        r["id"]: np.asarray(r["features"])
        for r in c.execute("select id,features from catalog order by id")
    }
    rows = [
        (r["uid"], r["item"], r["kind"], r["occurred"].isoformat())
        for r in c.execute(
            "select uid,item,kind,occurred from events where processed is not null order by occurred,seq"
        )
    ]
    return items, rows


def fingerprint(items, rows):
    h = hashlib.sha256()
    for key, vec in items.items():
        h.update(json.dumps([key, vec.tolist()]).encode())
    for row in rows:
        h.update(json.dumps(row).encode())
    return h.hexdigest()


def split(rows):
    if len(rows) < 10:
        raise ValueError("At least ten processed events are required")
    a, b = int(0.7 * len(rows)), int(0.85 * len(rows))
    while a and rows[a - 1][3] == rows[a][3]:
        a -= 1
    while b and rows[b - 1][3] == rows[b][3]:
        b -= 1
    if not 0 < a < b < len(rows):
        raise ValueError("Not enough distinct time periods for three splits")
    return rows[:a], rows[a:b], rows[b:]


def run(items, rows):
    train, val, test = split(rows)
    keys = list(items)
    ix = {k: i for i, k in enumerate(keys)}
    raw = np.stack(list(items.values()))
    train_events = [r[:3] for r in train]
    pop = np.zeros(len(keys))
    for _, i, k, _ in train:
        pop[ix[i]] += WEIGHT[k]
    popular = np.log1p(pop) / max(1, np.log1p(pop).max())

    def assess(prefix, period, w=None, blend=0.0):
        histories = {}
        seen = defaultdict(set)
        for u, i, k, _ in prefix:
            histories[u] = profile(histories.get(u, np.zeros(D)), items[i], k)
            seen[u].add(ix[i])
        target = defaultdict(set)
        for u, i, _, _ in period:
            if ix[i] not in seen[u]:
                target[u].add(ix[i])
        if not target:
            raise ValueError("No unseen holdout targets in a period")
        if w is not None:
            vectors = encode(raw, np.asarray(w["item"]))
            a = np.asarray(w["user"])
        covered = set()
        scores = []
        cohorts = defaultdict(list)
        for u, truth in target.items():
            if u not in histories or w is None:
                s = popular.copy()
            else:
                s = (1 - blend) * (vectors @ encode(histories[u], a)) + blend * popular
            s[list(seen[u])] = -np.inf
            top = np.argsort(-s, kind="stable")[:10]
            top = top[np.isfinite(s[top])]
            hits = np.array([int(j in truth) for j in top], dtype=float)
            discounts = 1 / np.log2(np.arange(10) + 2)
            ndcg = float(
                hits @ discounts[: len(top)] / discounts[: min(10, len(truth))].sum()
            )
            recall = float(hits.sum() / len(truth))
            rr = float(1 / (1 + np.argmax(hits))) if hits.any() else 0.0
            scores.append([float(hits.sum() / 10), recall, ndcg, rr])
            cohorts["cold" if u not in histories else "warm"].append(recall)
            covered.update(top.tolist())
        return dict(
            zip(
                ["precision@10", "recall@10", "ndcg@10", "mrr@10"],
                map(float, np.mean(scores, axis=0)),
            )
        ) | {
            "coverage@10": len(covered) / len(keys),
            "users": len(scores),
            "cohorts": {
                k: {"users": len(v), "recall@10": float(np.mean(v))}
                for k, v in cohorts.items()
            },
        }

    content = fit(items, [])
    validation = {
        "popularity": assess(train, val),
        "content": assess(train, val, content),
    }
    options = {}
    for epochs in (2, 6):
        w = fit(items, train_events, epochs)
        for blend in (0.0, 0.26):
            key = f"tower_{epochs}_pop_{blend}"
            validation[key] = assess(train, val, w, blend)
            options[key] = (w, blend, epochs)
    best = max(options, key=lambda k: validation[k]["ndcg@10"])
    w, blend, epochs = options[best]
    prefix = train + val
    result = {
        "popularity": assess(prefix, test),
        "content": assess(prefix, test, content),
        "tower": assess(prefix, test, w, blend),
    }
    return {
        **result,
        "users": result["tower"]["users"],
        "validation": validation,
        "selected": best,
        "epochs": epochs,
        "pop_weight": blend,
        "data_hash": fingerprint(items, rows),
        "period_sizes": [len(train), len(val), len(test)],
        "validation_start": val[0][3],
        "test_start": test[0][3],
        "warm_validation_users": validation[best]["cohorts"]
        .get("warm", {})
        .get("users", 0),
        "warm_test_users": result["tower"]["cohorts"].get("warm", {}).get("users", 0),
    }


def evaluate(c):
    return run(*snapshot(c))
