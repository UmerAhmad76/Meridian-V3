"""Interactive local setup. No credentials are sent outside the chosen database."""

import os
from getpass import getpass
from pathlib import Path
from urllib.parse import quote

import psycopg


def main():
    path = Path(__file__).resolve().parent.parent / ".env"
    if path.exists() or os.getenv("DATABASE_URL"):
        print("Using existing .env or DATABASE_URL. No settings overwritten.")
        return
    port = int(input("Local PostgreSQL port [5432] ").strip() or 5432)
    db = input("Existing database [meridian_v3] ").strip() or "meridian_v3"
    user = input("PostgreSQL role [postgres] ").strip() or "postgres"
    password = getpass("Local database password (hidden) ")
    uri = f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@127.0.0.1:{port}/{quote(db, safe='')}"
    with psycopg.connect(uri, connect_timeout=5) as c:
        print("Connected to", c.info.dbname)
    with path.open("x", encoding="utf8") as f:
        f.write("DATABASE_URL=" + uri + "\n")
    path.chmod(0o600)


if __name__ == "__main__":
    main()
    import secrets

    from dotenv import dotenv_values

    path = Path(__file__).resolve().parent.parent / ".env"
    if not os.getenv("JWT_SECRET") and not dotenv_values(path).get("JWT_SECRET"):
        with path.open("a", encoding="utf8") as f:
            f.write("\nJWT_SECRET=" + secrets.token_urlsafe(64) + "\n")
        path.chmod(0o600)
