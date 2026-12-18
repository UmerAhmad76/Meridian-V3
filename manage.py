import argparse
import csv
import json
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
from meridian.api import Event, Item
from meridian.engine import (
    connect,
    ingest,
    init,
    insert_item,
    process,
    rebuild,
    seed,
    worker,
)


def load(c, kind, path):
    from datetime import datetime

    previous = None
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if kind == "items":
                n += insert_item(c, **Item(**row).model_dump())
            else:
                row["rid"] = row.get("rid") or None
                raw = row.pop("occurred", None)
                occurred = datetime.fromisoformat(raw) if raw else None
                if occurred is not None:
                    if occurred.tzinfo is None or (
                        previous is not None and occurred < previous
                    ):
                        raise ValueError(
                            "Use timezone-aware timestamps in chronological order"
                        )
                    previous = occurred
                n += int(ingest(c, occurred=occurred, **Event(**row).model_dump()))
    return {"inserted": n}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=[
            "init",
            "seed",
            "train",
            "worker",
            "drain",
            "items",
            "events",
            "evaluate",
            "serve",
        ],
    )
    parser.add_argument("path", nargs="?")
    args = parser.parse_args()
    cmd = args.command
    if cmd == "init":
        from alembic import command
        from alembic.config import Config

        command.upgrade(Config("alembic.ini"), "head")
    if cmd == "train":
        from meridian.registry import stage

        stage()
        raise SystemExit(0)
    if cmd == "worker":
        worker()
    elif cmd == "serve":
        import uvicorn

        uvicorn.run(
            "meridian.api:app",
            host="127.0.0.1",
            port=8000,
            workers=int(os.getenv("WEB_WORKERS", "1")),
            proxy_headers=bool(os.getenv("TRUSTED_PROXY")),
            forwarded_allow_ips=os.getenv("TRUSTED_PROXY", "127.0.0.1"),
        )
    else:
        with connect() as c:
            if cmd == "evaluate":
                from meridian.evaluate import evaluate

                print(json.dumps(evaluate(c), indent=2))
            elif cmd in ("items", "events"):
                if not args.path:
                    parser.error("Include CSV path")
                print(load(c, cmd, args.path))
            elif cmd == "drain":
                while process(c):
                    c.commit()
            else:
                print({"init": init, "train": rebuild, "seed": seed}[cmd](c) or "Ready")
