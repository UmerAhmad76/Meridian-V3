"""Offline training and operator-controlled publication with monotonic serving versions."""

import argparse
import hashlib
import json

import numpy as np
from psycopg.types.json import Jsonb

from meridian.engine import ROOT, connect
from meridian.evaluate import run, snapshot
from meridian.model import encode, fit


def checksum(w):
    return hashlib.sha256(
        json.dumps(w, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def stage():
    from meridian.training import track

    with connect() as c:
        c.execute("set transaction isolation level repeatable read, read only")
        version = c.execute("select version from model").fetchone()["version"]
        items, rows = snapshot(c)
    report = run(items, rows)
    w = fit(items, [r[:3] for r in rows], report["epochs"])
    w["pop_weight"] = report["pop_weight"]
    run_id = track(w, version + 1, ROOT)
    with connect() as c:
        row = c.execute(
            """insert into candidates(weights,fingerprint,report,run_id,source_version)
          values(%s,%s,%s,%s,%s) returning id""",
            (Jsonb(w), checksum(w), Jsonb(report), run_id, version),
        ).fetchone()
    print(json.dumps({"candidate": row["id"], "report": report}, indent=2))


def publish(c, key, rollback=False):
    old = c.execute("select version,weights from model for update").fetchone()
    if rollback:
        row = c.execute(
            "select c.* from deployments d join candidates c on c.id=d.candidate where d.version=%s and d.version<%s",
            (key, old["version"]),
        ).fetchone()
    else:
        row = c.execute("select * from candidates where id=%s", (key,)).fetchone()
    if not row or checksum(row["weights"]) != row["fingerprint"]:
        raise ValueError("Missing or inconsistent model artifact")
    if not rollback:
        r = row["report"]
        if row["source_version"] != old["version"]:
            raise ValueError("Stale model. Train a fresh candidate")
        if (
            not r
            or min(r["warm_validation_users"], r["warm_test_users"]) < 10
            or any(
                r["tower"][k] < max(r["popularity"][k], r["content"][k])
                for k in ("ndcg@10", "recall@10")
            )
        ):
            raise ValueError(
                "Insufficient evaluation support or regression against baselines"
            )
    if not c.execute(
        "select 1 from deployments where version=%s", (old["version"],)
    ).fetchone():
        previous = c.execute(
            "insert into candidates(weights,fingerprint,source_version) values(%s,%s,%s) returning id",
            (Jsonb(old["weights"]), checksum(old["weights"]), old["version"]),
        ).fetchone()
        c.execute(
            "insert into deployments(version,candidate,reason) values(%s,%s,'snapshot')",
            (old["version"], previous["id"]),
        )
    w = row["weights"]
    a, b, centers = [np.asarray(w[k]) for k in ("user", "item", "centers")]
    # Readers and the event worker acquire a shared model lock. Read live features under this lock.
    for r in c.execute("select id,features from catalog order by id"):
        v = encode(r["features"], b)
        if not np.isfinite(v).all():
            raise ValueError("Non-finite item vector")
        c.execute(
            "update catalog set embedding=%s,bucket=%s where id=%s",
            (v.tolist(), int((centers @ v).argmax()), r["id"]),
        )
    for r in c.execute("select uid,features from profiles"):
        v = encode(r["features"], a)
        if not np.isfinite(v).all():
            raise ValueError("Non-finite user vector")
        c.execute(
            "update profiles set embedding=%s where uid=%s", (v.tolist(), r["uid"])
        )
    v = old["version"] + 1
    c.execute("update model set weights=%s,version=%s", (Jsonb(w), v))
    c.execute(
        "insert into deployments(version,candidate,reason) values(%s,%s,%s)",
        (v, row["id"], "rollback" if rollback else "promote"),
    )
    c.execute(
        "insert into training_runs(version,run_id,loss,pairs) values(%s,%s,%s,%s)",
        (v, row["run_id"], Jsonb(w["loss"]), w["pairs"]),
    )
    return v


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["stage", "promote", "rollback", "list"])
    p.add_argument("id", nargs="?", type=int)
    args = p.parse_args()
    if args.action == "stage":
        stage()
    elif args.action == "list":
        with connect() as c:
            print(
                json.dumps(
                    c.execute(
                        "select id,created,report,source_version from candidates order by id desc limit 10"
                    ).fetchall(),
                    default=str,
                    indent=2,
                )
            )
            print(
                c.execute(
                    "select * from deployments order by version desc limit 20"
                ).fetchall()
            )
    else:
        if args.id is None:
            p.error("Specify candidate ID for promote or serving version for rollback")
        with connect() as c:
            version = publish(c, args.id, args.action == "rollback")
        print("Active version", version)
