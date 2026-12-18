import os
import uuid
from datetime import timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from meridian import api
import meridian.engine as db
from meridian.accounts import Account, Recovery, Store, allowed, now, reset_code
from meridian.evaluate import evaluate
from meridian.model import assign, features, fit, rank, unit


def test_split():
    assert all(
        assign(str(i), "a", 0) == "A" and assign(str(i), "b", 100) == "B"
        for i in range(100)
    )
    assert 450 < sum(assign(str(i), "test", 50) == "B" for i in range(1000)) < 550


def test_model():
    items = {str(i): features(str(i), "Lens", "Photo") for i in range(4)}
    m = fit(items, [("u", str(i % 4), "view") for i in range(20)])
    assert m["pairs"] == 19 and not np.allclose(m["user"], m["item"])
    assert np.isfinite(unit(np.zeros(96))).all()


def test_explore():
    rows = [
        {
            "id": i,
            "title": "Mug",
            "category": "a",
            "price_cents": 100,
            "popularity": 10 - i,
            "embedding": [1, 0],
        }
        for i in range(11)
    ]
    assert rank(rows, [1, 0], "B", 4)[3]["id"] == 10


@pytest.fixture(scope="module")
def client():
    if not db.URL:
        pytest.skip("Set DATABASE_URL to test PostgreSQL")
    schema = "test_" + uuid.uuid4().hex
    with db.connect() as c:
        c.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
    old = os.environ.get("PGOPTIONS")
    os.environ["PGOPTIONS"] = "-c search_path=" + schema
    from alembic import command
    from alembic.config import Config

    from meridian.accounts import orm

    orm.dispose()
    os.environ["JWT_SECRET"] = os.urandom(40).hex()
    os.environ["COOKIE_SECURE"] = "0"
    os.environ["MLFLOW_TRACKING_URI"] = (
        (db.ROOT / "runtime" / "testml").resolve().as_uri()
    )
    os.environ["ALLOWED_HOSTS"] = "testserver,127.0.0.1"
    os.environ.pop("SMTP_HOST", None)
    try:
        command.upgrade(Config("alembic.ini"), "head")
        with db.connect() as c:
            assert c.execute("select current_schema() s").fetchone()["s"] == schema
            db.init(c)
            db.init(c)
            db.seed(c)
        with TestClient(
            api.app, base_url="http://127.0.0.1", headers={"X-Meridian": "1"}
        ) as test:
            yield test
    finally:
        orm.dispose()
        if old is None:
            os.environ.pop("PGOPTIONS", None)
        else:
            os.environ["PGOPTIONS"] = old
        with db.connect() as c:
            c.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(schema)))


def test_evaluation(client):
    with db.connect() as c:
        report = evaluate(c)
        assert report["tower"]["recall@10"] > report["popularity"]["recall@10"]


def test_locked_worker(client):
    with db.connect() as a, db.connect() as b:
        db.ingest(a, uuid.uuid4(), "a", "p1-00", "click")
        a.commit()
        assert db.process(a) == 1
        assert db.process(b) == 0
        a.rollback()
        assert db.process(b) == 1


def test_import_and_embedding_change(client, tmp_path):
    from manage import load

    catalog = tmp_path / "products.csv"
    catalog.write_text("id,title,category,price_cents\nextra,Desk Stand,Desk,4999\n")
    log = tmp_path / "events.csv"
    log.write_text(f"eid,uid,item,kind\n{uuid.uuid4()},user-1,extra,cart\n")
    with db.connect() as c:
        assert load(c, "items", catalog)["inserted"] == 1
        assert load(c, "events", log)["inserted"] == 1
        assert load(c, "events", log)["inserted"] == 0
        before = c.execute("select embedding from catalog where id='extra'").fetchone()
        assert db.process(c) == 1
        after = c.execute("select embedding from catalog where id='extra'").fetchone()
        assert not np.allclose(before["embedding"], after["embedding"])


@pytest.fixture
def account(client):
    client.cookies.clear()
    data = {
        "name": "Test",
        "email": uuid.uuid4().hex + "@example.org",
        "password": uuid.uuid4().hex,
    }
    response = client.post("/api/auth/register", json=data)
    assert response.status_code == 201, response.text
    return response.json() | {"password": data["password"]}


@pytest.fixture
def administrator(account):
    with Store.begin() as s:
        s.get(Account, account["id"]).admin = True
    return account


def test_public(client):
    client.cookies.clear()
    r = client.get("/")
    assert (
        r.status_code == 200
        and "frame-ancestors" in r.headers["content-security-policy"]
    )
    assert client.get("/health").json()["ok"]
    assert client.get("/api/me").status_code == 401
    assert (
        client.post(
            "/api/recommend", headers={"origin": "https://example.org"}
        ).status_code
        == 403
    )
    assert client.post("/api/recommend", headers={"X-Meridian": "0"}).status_code == 403
    assert client.post("/api/recommend", content="x" * 17000).status_code == 413
    assert client.get("/.env").status_code == 404


@pytest.mark.parametrize("route", ["audit", "users", "metrics", "openapi.json"])
def test_admin_guard(client, account, route):
    assert client.get("/api/admin/" + route).status_code == 403


def test_auth(client, account):
    creds = {k: account[k] for k in ("email", "password")}
    assert "password" not in client.get("/api/me").json()
    old = client.cookies.get("refresh")
    assert client.post("/api/auth/refresh").status_code == 200
    latest = client.cookies.get("refresh")
    assert old != latest
    assert (
        client.post(
            "/api/auth/refresh", headers={"Cookie": "refresh=" + old}
        ).status_code
        == 401
    )
    assert client.patch("/api/me", json={"name": "Updated"}).json()["name"] == "Updated"
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/me").status_code == 401
    login = client.post("/api/auth/login", json=creds)
    assert login.status_code == 200 and "HttpOnly" in login.headers["set-cookie"]
    assert (
        client.post(
            "/api/me/password",
            json={"current": creds["password"], "password": uuid.uuid4().hex},
        ).status_code
        == 200
    )
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/login", json=creds).status_code == 401


def test_reset(client, account):
    assert (
        client.post("/api/auth/forgot", json={"email": account["email"]}).status_code
        == 202
    )
    with Store.begin() as s:
        code = reset_code(s, account["id"])
    payload = {"code": code, "password": uuid.uuid4().hex}
    assert client.post("/api/auth/reset", json=payload).status_code == 200
    assert client.post("/api/auth/reset", json=payload).status_code == 400
    assert client.get("/api/me").status_code == 401
    with Store.begin() as s:
        payload["code"] = reset_code(s, account["id"])
        s.flush()
        s.get(Recovery, account["id"]).expires = now() - timedelta(minutes=1)
    assert client.post("/api/auth/reset", json=payload).status_code == 400


def test_lockout(client, account):
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/login",
                json={"email": account["email"], "password": "incorrect-password"},
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": account["password"]},
        ).status_code
        == 401
    )
    key = uuid.uuid4().hex
    assert allowed(key, 1) and not allowed(key, 1)


def test_privileges(client, administrator):
    assert client.get("/api/admin/openapi.json").status_code == 200
    assert (
        client.patch(
            "/api/admin/users/" + administrator["id"],
            json={"admin": False, "active": False},
        ).status_code
        == 409
    )
    with Store.begin() as s:
        a = Account(
            email=uuid.uuid4().hex + "@example.org", name="Second", password="unusable"
        )
        s.add(a)
        s.flush()
    assert (
        client.patch(
            "/api/admin/users/" + a.id, json={"admin": False, "active": False}
        ).status_code
        == 200
    )
    assert client.get("/api/admin/users?q=" + a.email).json()[0]["active"] is False
    assert client.get("/api/admin/audit").json()


def test_products(client, administrator):
    d = {"id": "sku", "category": "Photo", "title": "Pro Lens", "price_cents": 1234}
    assert client.post("/api/items", json=d).status_code == 201
    assert client.post("/api/items", json=d).status_code == 409
    assert client.get("/api/items?q=sku").json()
    del d["id"]
    assert client.patch("/api/items/sku", json=d | {"active": False}).status_code == 200
    assert not client.get("/api/items?q=sku").json()


def test_feed(client, administrator):
    run = {"name": "test-run", "percent": 100}
    assert client.post("/api/admin/experiments", json=run).status_code == 201
    assert client.post("/api/admin/experiments", json=run).status_code == 409
    d = client.post("/api/recommend").json()
    assert d["cold"] and d["arm"] == "B"
    product = d["items"][0]
    e = {
        "eid": str(uuid.uuid4()),
        "item": product["id"],
        "kind": "cart",
        "rid": d["rid"],
    }
    assert client.post("/api/events", json=e | {"uid": "fake"}).status_code == 422
    assert client.post("/api/events", json=e | {"kind": "purchase"}).status_code == 422
    assert client.post("/api/events", json=e).json()["accepted"]
    assert not client.post("/api/events", json=e).json()["accepted"]
    assert client.post("/api/events", json=e | {"kind": "view"}).status_code == 422
    purchase = e | {
        "eid": str(uuid.uuid4()),
        "uid": administrator["id"],
        "kind": "purchase",
    }
    assert client.post("/api/admin/purchase", json=purchase).json()["accepted"]
    assert (
        client.post(
            "/api/admin/purchase", json=purchase | {"eid": str(uuid.uuid4())}
        ).status_code
        == 409
    )
    with db.connect() as c:
        c.execute(
            "update exposures set diversity=.1,latency_ms=300 where rid=%s", (d["rid"],)
        )
        assert db.process(c) >= 2
    report = client.get("/api/admin/metrics").json()
    assert report["arms"][0]["revenue"] == product["price_cents"] / 100
    assert len(report["alerts"]) == 3 and report["runs"][0]["run_id"]
    assert len(client.get("/api/history").json()) == 2
    warm = client.post("/api/recommend").json()
    assert not warm["cold"] and product["id"] not in [i["id"] for i in warm["items"]]


def test_invalid_access_cookie(client):
    client.cookies.clear()
    assert (
        client.get("/api/me", headers={"Cookie": "access=invalid"}).status_code == 401
    )


def test_expired_access_cookie(client, account):
    import jwt

    from meridian.accounts import secret

    claims = jwt.decode(
        client.cookies.get("access"), secret(), algorithms=["HS256"], audience="web"
    )
    claims["exp"] = now() - timedelta(minutes=2)
    value = jwt.encode(claims, secret(), algorithm="HS256")
    assert (
        client.get("/api/me", headers={"Cookie": "access=" + value}).status_code == 401
    )


def test_disabled_user_revocation(client, account):
    from meridian.accounts import revoke

    with Store.begin() as s:
        s.get(Account, account["id"]).active = False
        revoke(s, account["id"])
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/refresh").status_code == 401


def test_rate_limit(client, monkeypatch):
    monkeypatch.setenv("API_RPM", "0")
    assert client.get("/api/items").status_code == 429


def test_email_delivery(client, account, monkeypatch):
    from unittest.mock import MagicMock

    from meridian import auth

    monkeypatch.setenv("SMTP_HOST", "example.org")
    monkeypatch.setenv("SMTP_FROM", "operator@example.org")
    smtp = MagicMock()
    monkeypatch.setattr(auth.smtplib, "SMTP", smtp)
    auth.deliver(account["email"])
    conn = smtp.return_value.__enter__.return_value
    conn.starttls.assert_called_once()
    sent = conn.send_message.call_args.args[0]
    assert sent["To"] == account["email"]
    from meridian.accounts import digest

    with Store() as s:
        assert s.get(Recovery, account["id"]).digest == digest(
            sent.get_content().splitlines()[1]
        )


def test_search_delta(client):
    from meridian.retrieval import nearest

    with db.connect() as c:
        version = db.current(c)[0]
        p = c.execute(
            "select id,embedding from catalog where active order by id limit 1"
        ).fetchone()
        key = p["id"]
        assert key in nearest(c, version, p["embedding"])[0]
        c.execute("update catalog set active=false where id=%s", (key,))
        c.commit()
        assert key not in nearest(c, version, p["embedding"])[0]
        c.execute("update catalog set active=true where id=%s", (key,))
        c.commit()
        assert key in nearest(c, version, p["embedding"])[0]


def test_reject_cross_account_attribution(client):
    with db.connect() as c:
        d = db.recommend(c, "user-4")
        with pytest.raises(ValueError, match="Exposure"):
            db.ingest(c, uuid.uuid4(), "user-5", d["items"][0]["id"], "click", d["rid"])


def test_input_policy(client):
    payload = {
        "email": "bad@example.org",
        "password": "short",
        "name": "User",
        "admin": True,
    }
    result = client.post("/api/auth/register", json=payload)
    assert result.status_code == 422 and "short" not in result.text


@pytest.fixture(autouse=True)
def clean_counters(request):
    """Each API test starts with its own rate-limit budget in the test schema."""
    if "client" in request.fixturenames:
        request.getfixturevalue("client")
        with db.connect() as c:
            assert (
                c.execute("select current_schema() ns")
                .fetchone()["ns"]
                .startswith("test_")
            )
            c.execute("delete from quota")


def test_operator_cli(client, monkeypatch, capsys):
    import operator_cli

    email = uuid.uuid4().hex + "@example.org"
    p = uuid.uuid4().hex
    answers = iter([email, "Admin Tester", email])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(operator_cli, "getpass", lambda _: p)
    operator_cli.main("admin")
    operator_cli.main("recover")
    assert "Single-use code" in capsys.readouterr().out
    assert client.post("/api/auth/login", json={"email": email, "password": p}).json()[
        "admin"
    ]


def test_limiter_http(client):
    client.cookies.clear()
    for _ in range(30):
        assert client.post("/api/auth/refresh").status_code == 401
    # Fixed minute boundary can fall inside the loop.
    for _ in range(32):
        if client.post("/api/auth/refresh").status_code == 429:
            break
    else:
        pytest.fail("Rate limit did not activate")


def test_v3_discovery(client, account):
    r = client.get("/api/v1/discover", params={"maximum": 100000000, "sort": "low"})
    assert r.status_code == 200 and r.headers["x-request-id"]
    products = r.json()["items"]
    assert len(products) > 1
    assert products[0]["price_cents"] <= products[1]["price_cents"]
    item = products[0]["id"]
    assert client.put("/api/v1/saved", json={"item": item, "saved": True}).is_success
    assert [
        p["id"] for p in client.get("/api/discover?saved=true").json()["items"]
    ] == [item]
    assert client.put("/api/saved", json={"item": item, "saved": False}).is_success
    assert not client.get("/api/discover?saved=true").json()["items"]
    assert client.get("/api/discover?minimum=30&maximum=10").status_code == 422
    assert client.get("/api/admin/operations").status_code == 403


def test_v3_sessions(client, account):
    creds = {k: account[k] for k in ("email", "password")}
    assert client.post("/api/auth/login", json=creds).is_success
    sessions = client.get("/api/security").json()["sessions"]
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    other = next(s for s in sessions if not s["current"])
    assert client.delete("/api/security/sessions/" + other["id"]).is_success
    assert len(client.get("/api/security").json()["sessions"]) == 1
    assert client.post("/api/security/logout-all").is_success
    assert client.get("/api/me").status_code == 401


def test_v3_replay(client, account):
    stale = client.cookies.get("refresh")
    assert client.post("/api/auth/refresh").is_success
    with db.connect() as conn:
        from meridian.accounts import digest

        conn.execute(
            "update spent_tokens set used_at=now()-interval '60 seconds' where digest=%s",
            (digest(stale),),
        )
    assert (
        client.post(
            "/api/auth/refresh", headers={"Cookie": "refresh=" + stale}
        ).status_code
        == 401
    )
    assert client.get("/api/me").status_code == 401


def test_v3_verification(client, account, monkeypatch):
    from meridian.accounts import digest

    monkeypatch.setenv("REQUIRE_VERIFICATION", "1")
    assert client.get("/api/items").status_code == 403
    code = uuid.uuid4().hex
    with db.connect() as conn:
        conn.execute(
            "insert into identity_factors(owner,verify_digest,verify_until) values(%s,%s,now()+interval '1 minute')",
            (account["id"], digest(code)),
        )
    assert client.post("/api/security/verify", json={"code": code}).is_success
    assert client.post("/api/security/verify", json={"code": code}).status_code == 400
    assert client.get("/api/items").is_success


def test_v3_authenticator(client, account):
    import pyotp

    res = client.post("/api/security/enroll", json={"current": account["password"]})
    otp = pyotp.TOTP(res.json()["secret"])
    code = otp.now()
    result = client.post("/api/security/activate", json={"code": code})
    if result.status_code == 400 and otp.now() != code:
        result = client.post("/api/security/activate", json={"code": otp.now()})
    recovery = result.json()["recovery"]
    assert len(recovery) == 8 and client.get("/api/me").status_code == 401
    creds = {k: account[k] for k in ("email", "password")}
    assert client.post("/api/auth/login", json=creds).status_code == 401
    creds["otp"] = recovery[0]
    assert client.post("/api/auth/login", json=creds).is_success
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json=creds).status_code == 401


def test_v3_holdout():
    from meridian.evaluate import split

    rows = [("u", "i", "view", str(i // 2).zfill(3)) for i in range(100)]
    a, b, c = split(rows)
    assert a[-1][3] < b[0][3] and b[-1][3] < c[0][3]
    assert len(a + b + c) == len(rows)
    with pytest.raises(ValueError):
        split([rows[0]] * 100)


def test_v3_health(client, administrator):
    assert client.get("/live").is_success
    assert client.get("/api/admin/operations").is_success
    assert client.get("/ready").status_code == 503
    with db.connect() as conn:
        conn.execute(
            "insert into worker_status values('events',now(),1) on conflict(name) do update set seen=now()"
        )
    assert client.get("/ready").is_success


def test_v3_artifact_guard(client):
    from meridian.registry import publish

    with db.connect() as conn:
        version = conn.execute("select version from model").fetchone()["version"]
        row = conn.execute(
            "insert into candidates(weights,fingerprint,source_version) select weights,'bad',version from model returning id"
        ).fetchone()
        with pytest.raises(ValueError):
            publish(conn, row["id"])
        assert (
            conn.execute("select version from model").fetchone()["version"] == version
        )
        conn.rollback()
