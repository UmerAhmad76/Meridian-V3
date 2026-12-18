"""Grow only the synthetic catalog for an isolated load test."""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
from meridian.engine import connect, features, rebuild


def expand(c):
    base = c.execute(
        "select id,title,category,price_cents from catalog order by id"
    ).fetchall()
    if {r["id"] for r in base} != {f"p{i}-{j:02}" for i in range(8) for j in range(48)}:
        raise ValueError("Requires the original 384-item seed catalog")
    with (
        c.cursor() as cur,
        cur.copy(
            "copy catalog(id,title,category,price_cents,features,embedding,bucket) from stdin"
        ) as stream,
    ):
        for i in range(10000 - len(base)):
            row = base[i % len(base)]
            key = f"load-{i}"
            title = row["title"] + f" Edition {i}"
            x = features(key, title, row["category"]).tolist()
            stream.write_row((key, title, row["category"], row["price_cents"], x, x, 0))
    print(rebuild(c))
    c.execute("analyze catalog")


if __name__ == "__main__":
    with connect() as c:
        expand(c)
