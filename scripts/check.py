"""Run from the project root against a dedicated test database."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

root = Path(__file__).resolve().parent.parent
os.chdir(root)
load_dotenv(root / ".env")
if not os.getenv("MERIDIAN_TEST_URL"):
    raise SystemExit("Set MERIDIAN_TEST_URL to a dedicated PostgreSQL test database")
if os.environ["MERIDIAN_TEST_URL"] == os.getenv("DATABASE_URL"):
    raise SystemExit("Choose a separate test database")
os.environ.update(
    DATABASE_URL=os.environ["MERIDIAN_TEST_URL"],
    APP_ENV="test",
    REQUIRE_VERIFICATION="0",
    COOKIE_SECURE="0",
    SMTP_HOST="",
    ALLOWED_HOSTS="127.0.0.1,localhost",
    API_RPM="300",
)
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    if conn.info.encoding.lower().replace("-", "") != "utf8":
        raise SystemExit("Use a UTF-8 database")
npm = shutil.which("npm")
if not npm:
    raise SystemExit("Install Node.js and npm")


def run(*args):
    subprocess.run(args, check=True)


run(npm, "--prefix", "web", "ci")
run(npm, "--prefix", "web", "run", "build")
for args in (
    ["ruff", "check", "."],
    ["ruff", "format", "--check", "."],
    ["pytest", "-q", "--cov=.", "--timeout=180"],
    ["tests.browser_test"],
):
    run(sys.executable, "-m", *args)
