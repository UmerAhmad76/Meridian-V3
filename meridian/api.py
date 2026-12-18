import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import errors
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from meridian.accounts import allowed, secret
from meridian.auth import admin, router, user
from meridian.engine import ROOT, URL, dict_row, ingest, insert_item, metrics, recommend
from meridian.platform.discovery import router as discovery_router
from meridian.platform.identity import router as security_router

pool = ConnectionPool(
    URL,
    open=False,
    min_size=1,
    max_size=12,
    kwargs={"row_factory": dict_row},
    timeout=5,
)


@asynccontextmanager
async def lifespan(app):
    if not URL:
        raise RuntimeError("Set DATABASE_URL")
    secret()
    from meridian.platform.identity import mandatory, vault

    if mandatory() and (not os.getenv("SMTP_HOST") or not os.getenv("SMTP_FROM")):
        raise RuntimeError("Configure SMTP for required verification")
    if os.getenv("APP_ENV", "development") not in {"development", "test", "production"}:
        raise RuntimeError("Unknown APP_ENV")
    if os.getenv("APP_ENV") == "production":
        if (
            os.getenv("COOKIE_SECURE") != "1"
            or not os.getenv("ALLOWED_HOSTS")
            or "*" in os.environ["ALLOWED_HOSTS"]
            or not os.getenv("MFA_KEY")
        ):
            raise RuntimeError(
                "Production requires Secure cookies, explicit hosts and MFA_KEY"
            )
    vault()
    pool.open(wait=True, timeout=8)
    try:
        yield
    finally:
        pool.close()


app = FastAPI(
    title="Meridian • Recommendations",
    version="3.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")]


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Item(Data):
    id: Key
    title: str = Field(min_length=1, max_length=150)
    category: str = Field(min_length=1, max_length=60)
    price_cents: int = Field(gt=0, le=100000000)


class Event(Data):
    eid: UUID
    uid: Key
    item: Key
    kind: Literal["view", "click", "cart", "purchase"]
    rid: UUID | None = None


class Run(Data):
    name: Key
    percent: int = Field(ge=0, le=100)


app.include_router(router)
app.include_router(security_router)
app.include_router(discovery_router)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(","),
)


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse(
        {
            "detail": "Check "
            + ", ".join(str(e["loc"][-1]) for e in exc.errors() if e["loc"])
        },
        422,
    )


@app.middleware("http")
async def protect(req: Request, call_next):
    import json
    import logging
    from time import perf_counter
    from uuid import uuid4

    started = perf_counter()
    request_id = uuid4().hex
    path = req.url.path
    if path.startswith("/api/v1/"):
        path = "/api/" + path[len("/api/v1/") :]
        req.scope["path"] = path
        req.scope["raw_path"] = path.encode("utf-8")
    res = None
    if path.startswith("/api/"):
        write = req.method not in ("GET", "HEAD")
        origin = req.headers.get("origin")
        if write and (
            req.headers.get("x-meridian") != "1"
            or (origin and origin != str(req.base_url).rstrip("/"))
        ):
            res = JSONResponse({"detail": "Origin or request header rejected"}, 403)
        elif (
            not req.headers.get("content-length", "0").isdigit()
            or int(req.headers.get("content-length", "0")) > 16384
            or "transfer-encoding" in req.headers
        ):
            res = JSONResponse({"detail": "Body exceeds the API limit"}, 413)
        else:
            sensitive = (
                path.startswith(("/api/auth/", "/api/security/"))
                or path == "/api/me/password"
            )
            ip = req.client.host if req.client else "unknown"
            if not await run_in_threadpool(
                allowed,
                ip + (":auth" if sensitive else ":api"),
                30 if sensitive else int(os.getenv("API_RPM", "300")),
            ):
                res = JSONResponse(
                    {"detail": "Too many requests. Retry next minute."}, 429
                )
    if res is None:
        res = await call_next(req)
    res.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'",
        }
    )
    if os.getenv("COOKIE_SECURE") == "1":
        res.headers["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith("/api/"):
        res.headers["Cache-Control"] = "no-store"
    res.headers["X-Request-ID"] = request_id
    logging.getLogger("uvicorn.error").info(
        json.dumps(
            {
                "request": request_id,
                "route": getattr(req.scope.get("route"), "path", "static"),
                "method": req.method,
                "status": res.status_code,
                "ms": round((perf_counter() - started) * 1000, 2),
            }
        )
    )
    return res


@app.get("/live")
def live():
    return {"ok": True}


@app.get("/ready")
def ready():
    try:
        with pool.connection() as c:
            ok = c.execute(
                "select exists(select 1 from model) and exists(select 1 from worker_status where name='events' and seen>now()-interval '90 seconds') as ready"
            ).fetchone()["ready"]
    except Exception:
        ok = False
    return JSONResponse({"ready": ok}, 200 if ok else 503)


@app.get("/health")
def health():
    with pool.connection() as c:
        c.execute("select version from model").fetchone()
        return {"ok": True}


@app.get("/api/admin/openapi.json")
def spec(a=Depends(admin)):
    return app.openapi()


def audit(c, a, action, target):
    c.execute(
        "insert into audit(actor,action,target,created) values(%s,%s,%s,now())",
        (a.id, action, target),
    )


@app.post("/api/items", status_code=201)
def add(data: Item, a=Depends(admin)):
    with pool.connection() as c:
        if not insert_item(c, **data.model_dump()):
            raise HTTPException(409, "Product already exists")
        audit(c, a, "product created", data.id)
        return data


class Edit(Data):
    title: str = Field(min_length=1, max_length=150)
    price_cents: int = Field(gt=0, le=100000000)
    category: str = Field(min_length=1, max_length=60)
    active: bool


@app.patch("/api/items/{key}")
def update(key: Key, data: Edit, a=Depends(admin)):
    from meridian.engine import current, encode, features

    with pool.connection() as c:
        _, _, b, centers = current(c)
        x = features(key, data.title, data.category)
        v = encode(x, b)
        if not c.execute(
            """update catalog set title=%s,category=%s,price_cents=%s,active=%s,features=%s,embedding=%s,bucket=%s where id=%s""",
            (
                data.title,
                data.category,
                data.price_cents,
                data.active,
                x.tolist(),
                v.tolist(),
                int((centers @ v).argmax()),
                key,
            ),
        ).rowcount:
            raise HTTPException(404, "Unknown product")
        audit(c, a, "product updated", key)
        return data


@app.get("/api/items")
def catalog(
    q: str = Query("", max_length=100),
    page: int = Query(0, ge=0, le=100000),
    all_items: bool = False,
    u=Depends(user),
):
    with pool.connection() as c:
        return c.execute(
            """select id,title,category,price_cents,active from catalog where (active or %s)
        and position(lower(%s) in lower(title||' '||category||' '||id))>0 order by created desc,id limit 12 offset %s""",
            (u.admin and all_items, q, page * 12),
        ).fetchall()


class Feedback(Data):
    eid: UUID
    item: Key
    kind: Literal["view", "click", "cart"]
    rid: UUID | None = None


@app.post("/api/events", status_code=202)
def event(data: Feedback, u=Depends(user)):
    with pool.connection() as c:
        try:
            return {"accepted": ingest(c, uid=u.id, **data.model_dump())}
        except ValueError as e:
            raise HTTPException(422, str(e)) from e


@app.post("/api/admin/purchase", status_code=202)
def purchase(data: Event, a=Depends(admin)):
    if data.kind != "purchase" or not data.rid:
        raise HTTPException(422, "An attributed purchase is required")
    with pool.connection() as c:
        if not c.execute(
            "select 1 from events where rid=%s and item=%s and uid=%s and kind='cart'",
            (data.rid, data.item, data.uid),
        ).fetchone():
            raise HTTPException(422, "Missing cart event")
        receipt = c.execute(
            "insert into receipts values(%s,%s,%s) on conflict do nothing returning eid",
            (data.rid, data.item, data.eid),
        ).fetchone()
        if not receipt:
            if c.execute(
                "select 1 from receipts where rid=%s and item=%s and eid=%s",
                (data.rid, data.item, data.eid),
            ).fetchone():
                return {"accepted": False}
            raise HTTPException(409, "Duplicate purchase")
        try:
            result = ingest(c, **data.model_dump())
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if result:
            audit(c, a, "purchase confirmed", str(data.eid))
        return {"accepted": result}


@app.get("/api/history")
def history(u=Depends(user)):
    with pool.connection() as c:
        return c.execute(
            """select e.eid,e.kind,e.received,c.title,e.item,e.rid,e.processed from events e join catalog c on e.item=c.id where uid=%s order by seq desc limit 50""",
            (u.id,),
        ).fetchall()


@app.post("/api/recommend")
def feed(k: int = Query(12, ge=1, le=30), u=Depends(user)):
    with pool.connection() as c:
        return recommend(c, u.id, k)


@app.get("/api/admin/metrics")
def report(name: Key | None = None, a=Depends(admin)):
    with pool.connection() as c:
        r = metrics(c, name)
        r["runs"] = c.execute(
            "select * from training_runs order by version desc limit 10"
        ).fetchall()
        r["experiments"] = c.execute(
            "select * from experiments order by created desc limit 50"
        ).fetchall()
        r["counts"] = c.execute(
            """select (select count(*) from catalog where active) products,(select count(*) from profiles) profiles,(select count(*) from accounts) users,(select count(*) from events) events"""
        ).fetchone()
        r["orders"] = c.execute(
            """select e.uid,e.rid,e.item,c.title,e.received from events e join catalog c on c.id=e.item where e.kind='cart' and e.rid is not null and not exists(select 1 from events p where p.rid=e.rid and p.item=e.item and p.kind='purchase') order by e.seq desc limit 20"""
        ).fetchall()
        return r


@app.post("/api/admin/experiments", status_code=201)
def launch(run: Run, a=Depends(admin)):
    with pool.connection() as c:
        c.execute("lock table experiments in share row exclusive mode")
        c.execute("update experiments set live=false where live")
        try:
            c.execute(
                "insert into experiments(name,percent) values(%s,%s)",
                (run.name, run.percent),
            )
        except errors.UniqueViolation as e:
            raise HTTPException(409, "Use a unique run name") from e
        audit(c, a, "experiment launched", run.name)
    return run


app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True, check_dir=False))
