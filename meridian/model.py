"""Two independently trainable linear towers and a spherical coarse index."""

import hashlib

import numpy as np

D = 96
WEIGHT = {"view": 1, "click": 2, "cart": 4, "purchase": 6}


def unit(x):
    x = np.asarray(x, dtype=float)
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)


def features(item, title, category):
    v = np.zeros(D)

    def add(token, weight):
        h = int.from_bytes(
            hashlib.blake2s(token.lower().encode(), digest_size=8).digest(), "big"
        )
        v[h % D] += weight if h % 2**32 < 2**31 else -weight

    add("id/" + item, 1)
    for i in range(3):
        add(f"category/{i}/" + category, 1.3)
    for word in title.split():
        add("word/" + word, 0.6)
    return unit(v)


def profile(previous, item, kind):
    alpha = 1 - 0.84 ** WEIGHT[kind]
    return unit((1 - alpha) * np.asarray(previous) + alpha * np.asarray(item))


def pairs(items, events):
    history = {}
    for uid, item, kind in events:
        x = items[item]
        if uid in history:
            yield history[uid], x
        history[uid] = profile(history.get(uid, np.zeros(D)), x, kind)


def fit(items, events, epochs=6):
    rng = np.random.default_rng(71)
    examples = list(pairs(items, events))
    a = np.eye(D)
    b = np.eye(D)
    losses = []
    if examples:
        from meridian.training import optimize

        a, b, losses = optimize(examples, D, epochs)
    vectors = encode(np.stack(list(items.values())), b)
    n = min(len(vectors), 10000)
    sample = vectors[rng.choice(len(vectors), n, replace=False)]
    k = min(n, 512, max(1, int(len(items) ** 0.5)))
    centers = sample[:k].copy()
    for _ in range(7):
        labels = (sample @ centers.T).argmax(1)
        for j in np.unique(labels):
            centers[j] = unit(sample[labels == j].mean(0))
    return {
        "user": a.tolist(),
        "item": b.tolist(),
        "centers": centers.tolist(),
        "loss": losses,
        "pairs": len(examples),
    }


def assign(uid, name, percent):
    h = hashlib.sha256(f"{name}:{uid}".encode()).digest()
    return "B" if int.from_bytes(h[:8], "big") % 10000 < percent * 100 else "A"


def rank(rows, q, arm, k, pop_weight=0.26):
    # Cosine retrieval, feature scoring, then category-aware greedy selection.
    if not rows:
        return []
    sims = unit([r["embedding"] for r in rows]) @ q
    pop = np.log1p([r["popularity"] for r in rows])
    pop /= max(1, pop.max())
    score = (1 - pop_weight) * sims + pop_weight * pop
    fresh = [i for i, r in enumerate(rows) if r["popularity"] == 0]
    pool = list(
        dict.fromkeys(
            [int(i) for i in np.argsort(-sims)[: max(80, 4 * k)]]
            + list(range(min(30, len(rows))))
            + fresh[:10]
        )
    )
    result = []
    counts = {}
    for pos in range(min(k, len(pool))):

        def value(i):
            c = counts.get(rows[i]["category"], 0)
            return score[i] - (0.21 if arm == "B" else 0.05) * c

        choices = (
            [i for i in pool if i in fresh]
            if arm == "B" and pos == min(3, k - 1)
            else []
        )
        best = max(choices or pool, key=value)
        pool.remove(best)
        row = rows[best]
        cat = row["category"]
        counts[cat] = counts.get(cat, 0) + 1
        result.append(
            {key: row[key] for key in ("id", "title", "category", "price_cents")}
            | {"score": round(float(score[best]), 5), "new": row["popularity"] == 0}
        )
    return result


def encode(x, tower):
    if tower.ndim == 2:
        return unit(x @ tower)
    return unit(np.tanh(x @ tower[0]) @ tower[1])
