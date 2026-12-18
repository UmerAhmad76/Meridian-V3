"""Identity and session storage shared by the CLI and API."""

import hashlib
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import DateTime, ForeignKey, create_engine, delete, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from meridian.engine import URL


class Base(DeclarativeBase):
    pass


def now():
    return datetime.now(timezone.utc)


def newid():
    return str(uuid.uuid4())


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(primary_key=True, default=newid)
    name: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    password: Mapped[str]
    admin: Mapped[bool] = mapped_column(default=False)
    active: Mapped[bool] = mapped_column(default=True)
    failures: Mapped[int] = mapped_column(default=0)
    locked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    def public(self):
        return {
            k: getattr(self, k)
            for k in ("id", "name", "email", "admin", "active", "created")
        }


class Login(Base):
    __tablename__ = "login_sessions"
    id: Mapped[str] = mapped_column(primary_key=True, default=newid)
    owner: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    digest: Mapped[str] = mapped_column(unique=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Recovery(Base):
    __tablename__ = "recovery"
    owner: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    digest: Mapped[str] = mapped_column(unique=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str | None]
    action: Mapped[str]
    target: Mapped[str | None]
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, index=True
    )


class Quota(Base):
    __tablename__ = "quota"
    key: Mapped[str] = mapped_column(primary_key=True)
    hits: Mapped[int]
    period: Mapped[int]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


def matches(password, encoded):
    try:
        return ph.verify(encoded, password)
    except VerificationError:
        return False


def db_engine():
    return create_engine(
        URL.replace("postgresql://", "postgresql+psycopg://", 1),
        pool_pre_ping=True,
        pool_size=8,
        max_overflow=8,
    )


orm = db_engine() if URL else None
Store = sessionmaker(orm, expire_on_commit=False)


def session():
    with Store() as db:
        yield db


def record(db, actor, action, target=None):
    db.add(Audit(actor=actor, action=action, target=target))


def revoke(db, uid):
    db.execute(delete(Login).where(Login.owner == uid))
    db.execute(delete(Recovery).where(Recovery.owner == uid))
    db.execute(
        text(
            "update identity_factors set pending=null,pending_until=null where owner=:u"
        ),
        {"u": uid},
    )


def reset_code(db, uid):
    raw = secrets.token_urlsafe(40)
    db.merge(
        Recovery(owner=uid, digest=digest(raw), expires=now() + timedelta(minutes=15))
    )
    return raw


def secret():
    key = os.environ.get("JWT_SECRET", "")
    if len(key) < 48:
        raise RuntimeError("Run python -m scripts.configure to generate JWT_SECRET")
    return key


def tokens(db, u, response, s=None):
    raw = secrets.token_urlsafe(48)
    if s is None:
        s = Login(owner=u.id, expires=now() + timedelta(days=7))
        db.add(s)
    s.digest = digest(raw)
    db.flush()
    access = jwt.encode(
        {
            "sub": u.id,
            "sid": s.id,
            "iss": "meridian",
            "aud": "web",
            "iat": now(),
            "exp": now() + timedelta(minutes=10),
        },
        secret(),
        algorithm="HS256",
    )
    for key, value, age in [("access", access, 600), ("refresh", raw, 604800)]:
        response.set_cookie(
            key,
            value,
            max_age=age,
            secure=os.environ.get("COOKIE_SECURE") == "1",
            httponly=True,
            samesite="strict",
        )
    db.commit()
    return u.public()


def access_user(db, token):
    try:
        claims = jwt.decode(
            token or "",
            secret(),
            algorithms=["HS256"],
            issuer="meridian",
            audience="web",
            options={"require": ["exp", "iat", "sid", "sub"]},
        )
    except jwt.InvalidTokenError:
        return None
    return db.scalar(
        select(Account)
        .join(Login)
        .where(
            Login.id == claims["sid"],
            Account.id == claims["sub"],
            Login.expires > now(),
            Account.active,
        )
    )


def allowed(key, limit):
    with Store.begin() as db:
        minute = int(time.time() // 60)
        n = db.scalar(
            text("""insert into quota(key,hits,period) values(:key,1,:m)
          on conflict(key) do update set hits=case when quota.period=excluded.period then quota.hits+1 else 1 end,period=excluded.period returning hits"""),
            {"key": digest(key), "m": minute},
        )
        if secrets.randbelow(500) == 0:
            db.execute(delete(Quota).where(Quota.period < minute - 60))
            db.execute(delete(Login).where(Login.expires < now()))
            db.execute(delete(Recovery).where(Recovery.expires < now()))
        return n <= limit
