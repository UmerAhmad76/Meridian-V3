"""Use libpq environment variables or a PostgreSQL service. No DSN in argv."""

import argparse
import subprocess
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("database")
p.add_argument("archive", type=Path)
p.add_argument("--restore-into-new-db", action="store_true")
args = p.parse_args()
if not args.database.replace("_", "").isalnum() or args.database.startswith("-"):
    p.error("Use a simple database name")
if args.restore_into_new_db:
    subprocess.run(
        ["pg_restore", "--list", str(args.archive.resolve())],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    subprocess.run(["createdb", args.database], check=True)
    subprocess.run(
        [
            "pg_restore",
            "--no-owner",
            "--exit-on-error",
            "--single-transaction",
            "-d",
            args.database,
            str(args.archive.resolve()),
        ],
        check=True,
    )
else:
    with args.archive.open("xb") as out:
        subprocess.run(
            ["pg_dump", "--format=custom", "--dbname", args.database],
            stdout=out,
            check=True,
        )
    subprocess.run(
        ["pg_restore", "--list", str(args.archive.resolve())],
        check=True,
        stdout=subprocess.DEVNULL,
    )
