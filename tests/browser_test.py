"""Black-box browser checks using a disposable PostgreSQL schema and local HTTP server."""

import os
import secrets
import socket
import subprocess
import sys
import time
import uuid
from contextlib import ExitStack

import httpx
from playwright.sync_api import sync_playwright
from psycopg import sql

from meridian.engine import ROOT, connect


def stop(process):
    process.terminate()
    process.wait(timeout=20)


def exercise():
    schema = "browser_" + uuid.uuid4().hex
    with connect() as c:
        c.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
    try:
        with ExitStack() as stack:
            env = os.environ.copy()
            env.update(
                PGOPTIONS="-c search_path=" + schema,
                JWT_SECRET=secrets.token_urlsafe(60),
                ALLOWED_HOSTS="127.0.0.1",
                COOKIE_SECURE="0",
                SMTP_HOST="",
                MLFLOW_TRACKING_URI=(ROOT / "runtime" / "testml").resolve().as_uri(),
            )
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            url = f"http://127.0.0.1:{port}"
            for command in ["init", "seed"]:
                subprocess.run(
                    [sys.executable, "manage.py", command], env=env, check=True
                )
            password = secrets.token_urlsafe(24)
            env["BROWSER_PASSWORD"] = password
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    """from meridian.accounts import Store,Account,ph,os
with Store.begin() as db:db.add(Account(name='Operator',email='operator@example.org',admin=True,password=ph.hash(os.environ['BROWSER_PASSWORD'])))""",
                ],
                env=env,
                check=True,
            )
            for cmd in [
                ["manage.py", "worker"],
                [
                    "-m",
                    "uvicorn",
                    "meridian.api:app",
                    "--port",
                    str(port),
                    "--no-access-log",
                ],
            ]:
                proc = subprocess.Popen([sys.executable, *cmd], env=env)
                stack.callback(stop, proc)
            for _ in range(90):
                try:
                    if httpx.get(url + "/health", trust_env=False).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError("API startup timed out")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
                page = browser.new_page(viewport={"width": 1366, "height": 900})
                page.set_default_timeout(12000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                page.locator(".preview").wait_for()
                if os.getenv("PREVIEW"):
                    page.screenshot(path=os.getenv("PREVIEW"))
                page.locator(".hero .primary").click()
                page.fill("[name=name]", "Avery")
                page.fill("[name=email]", "member@example.org")
                page.fill("[name=password]", password)
                page.locator("form button.primary").click()
                page.locator(".product button.secondary").first.click()
                page.get_by_text("Added", exact=True).wait_for()
                page.wait_for_timeout(1200)
                page.get_by_text("Refresh feed").click()
                page.get_by_text("1 interactions shaped", exact=False).wait_for()
                page.set_viewport_size({"width": 390, "height": 840})
                assert page.evaluate("document.body.scrollWidth") <= 390
                page.get_by_label("Menu", exact=True).click()
                page.locator('a[href="#activity"]').click()
                page.locator("main .line").filter(has_text="Processed").wait_for()
                page.get_by_label("Menu", exact=True).click()
                page.locator('a[href="#catalog"]').click()
                page.locator(".v3save").first.click()
                page.get_by_text("Saved to your collection.", exact=True).wait_for()
                page.get_by_label("Saved only").check()
                page.get_by_label("Search", exact=True).click()
                page.locator(".v3save[aria-pressed=true]").first.wait_for()
                page.get_by_label("Menu", exact=True).click()
                page.locator('a[href="#security"]').click()
                page.get_by_text("This session", exact=True).wait_for()
                page.get_by_label("Toggle theme").click()
                page.get_by_text("Sign out", exact=True).click()
                page.get_by_text("Sign in", exact=True).first.click()
                page.fill("[name=email]", "operator@example.org")
                page.fill("[name=password]", password)
                page.locator("form button.primary").click()
                page.get_by_text("Confirm purchase", exact=True).first.wait_for()
                page.on("dialog", lambda d: d.accept())
                page.get_by_text("Confirm purchase", exact=True).first.click()
                page.get_by_text("No pending confirmations.", exact=False).wait_for()
                for tab in ["users", "audit", "products", "models", "experiments"]:
                    page.locator(f'a[href="#{tab}"]').click()
                    page.locator("main .panel").first.wait_for()
                    assert page.evaluate("document.body.scrollWidth") <= 390, tab
                assert not errors, errors
                browser.close()
                print("Browser checks passed")
    finally:
        with connect() as c:
            c.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(schema)))


if __name__ == "__main__":
    exercise()
