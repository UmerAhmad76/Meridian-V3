import base64
import hashlib
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage

import jwt
import pyotp
from cryptography.fernet import Fernet
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text

from meridian.accounts import (
    Account,
    Login,
    Store,
    allowed,
    digest,
    matches,
    now,
    record,
    revoke,
    secret,
    session,
)

router = APIRouter(prefix="/api")


def mandatory():
    return (
        os.getenv("APP_ENV") == "production" or os.getenv("REQUIRE_VERIFICATION") == "1"
    )


def vault():
    key = os.getenv("MFA_KEY") or base64.urlsafe_b64encode(
        hashlib.sha256(("local-mfa:" + secret()).encode()).digest()
    )
    return Fernet(key)


def factors(db, uid):
    db.execute(
        text("insert into identity_factors(owner) values(:u) on conflict do nothing"),
        {"u": uid},
    )
    return (
        db.execute(
            text("select * from identity_factors where owner=:u for update"), {"u": uid}
        )
        .mappings()
        .one()
    )


def mail(uid):
    if not os.getenv("SMTP_HOST"):
        return
    with Store.begin() as db:
        u = db.get(Account, uid, with_for_update=True)
        if not u or not u.active or factors(db, uid)["verified"]:
            return
        address = u.email
        token = secrets.token_urlsafe(32)
        db.execute(
            text(
                "update identity_factors set verify_digest=:d,verify_until=now()+interval '20 minutes' where owner=:u"
            ),
            {"d": digest(token), "u": uid},
        )
    msg = EmailMessage()
    msg["To"] = address
    msg["From"] = os.environ["SMTP_FROM"]
    msg["Subject"] = "Verify your Meridian email"
    msg.set_content("Enter this verification code within 20 minutes:\n" + token)
    with smtplib.SMTP(
        os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10
    ) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


def check_otp(db, uid, f, code):
    otp = pyotp.TOTP(vault().decrypt(f["otp"].encode()).decode())
    step = int(time.time() // 30)
    for counter in (step, step - 1, step + 1):
        if counter > (f["last_step"] or -1) and secrets.compare_digest(
            otp.at(counter * 30), code
        ):
            db.execute(
                text("update identity_factors set last_step=:s where owner=:u"),
                {"u": uid, "s": counter},
            )
            return True
    if digest(code) in f["recovery"]:
        db.execute(
            text(
                "update identity_factors set recovery=array_remove(recovery,:d) where owner=:u"
            ),
            {"u": uid, "d": digest(code)},
        )
        return True
    return False


def authenticated(req: Request, db=Depends(session)):
    from meridian.accounts import access_user

    u = access_user(db, req.cookies.get("access"))
    if not u:
        raise HTTPException(401, "Please sign in")
    return u


def enforce(u, db):
    if mandatory() or (u.admin and os.getenv("APP_ENV") == "production"):
        f = (
            db.execute(
                text("select verified,otp from identity_factors where owner=:u"),
                {"u": u.id},
            )
            .mappings()
            .first()
        )
        if not f or not f["verified"]:
            raise HTTPException(403, "Verify your email in Account settings")
        if u.admin and os.getenv("APP_ENV") == "production" and not f["otp"]:
            raise HTTPException(403, "Set up MFA in Account settings")
    return u


class Proof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=6, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: str = Field(min_length=1, max_length=128)


def current_id(req):
    return jwt.decode(
        req.cookies["access"],
        secret(),
        algorithms=["HS256"],
        issuer="meridian",
        audience="web",
        options={"verify_exp": False},
    )["sid"]


@router.get("/security")
def status(req: Request, u=Depends(authenticated), db=Depends(session)):
    f = factors(db, u.id)
    sid = current_id(req)
    sessions = [
        {"id": x.id, "expires": x.expires, "current": x.id == sid}
        for x in db.scalars(
            select(Login).where(Login.owner == u.id, Login.expires > now())
        )
    ]
    return {
        "verified": f["verified"],
        "mfa": bool(f["otp"]),
        "sessions": sessions,
        "email_enabled": bool(os.getenv("SMTP_HOST")),
        "required": mandatory(),
        "require_mfa": u.admin and os.getenv("APP_ENV") == "production",
    }


@router.post("/security/resend")
def resend(tasks: BackgroundTasks, u=Depends(authenticated)):
    if not os.getenv("SMTP_HOST"):
        raise HTTPException(503, "Email service unavailable")
    if allowed("verify:" + u.id, 2):
        tasks.add_task(mail, u.id)
    return {"ok": True}


@router.post("/security/verify")
def verify(data: Proof, u=Depends(authenticated), db=Depends(session)):
    if not db.execute(
        text(
            "update identity_factors set verified=true,verify_digest=null,verify_until=null where owner=:u and verify_digest=:d and verify_until>now()"
        ),
        {"u": u.id, "d": digest(data.code)},
    ).rowcount:
        raise HTTPException(400, "Invalid or expired verification code")
    record(db, u.id, "email verified")
    db.commit()
    return {"ok": True}


@router.post("/security/enroll")
def enroll(data: Confirm, u=Depends(authenticated), db=Depends(session)):
    if not allowed("enroll:" + u.id, 5):
        raise HTTPException(429, "Please wait before trying again")
    db.refresh(u, with_for_update=True)
    if not matches(data.current, u.password):
        raise HTTPException(403, "Password confirmation failed")
    f = factors(db, u.id)
    if f["otp"] or (mandatory() and not f["verified"]):
        raise HTTPException(409, "Check email verification and MFA status")
    seed = pyotp.random_base32()
    db.execute(
        text(
            "update identity_factors set pending=:p,pending_until=now()+interval '10 minutes' where owner=:u"
        ),
        {"u": u.id, "p": vault().encrypt(seed.encode()).decode()},
    )
    db.commit()
    return {"secret": seed}


@router.post("/security/activate")
def activate(data: Proof, u=Depends(authenticated), db=Depends(session)):
    db.refresh(u, with_for_update=True)
    f = factors(db, u.id)
    if (
        not allowed("activate:" + u.id, 5)
        or f["otp"]
        or not f["pending"]
        or f["pending_until"] <= now()
    ):
        raise HTTPException(400, "Restart MFA setup")
    otp = pyotp.TOTP(vault().decrypt(f["pending"].encode()).decode())
    step = int(time.time() // 30)
    if not secrets.compare_digest(otp.at(step * 30), data.code):
        raise HTTPException(400, "Invalid code")
    codes = [secrets.token_hex(10) for _ in range(8)]
    db.execute(
        text(
            "update identity_factors set otp=pending,pending=null,pending_until=null,last_step=:s,recovery=:codes where owner=:u"
        ),
        {"u": u.id, "s": step, "codes": [digest(code) for code in codes]},
    )
    revoke(db, u.id)
    record(db, u.id, "MFA activated")
    db.commit()
    return {"recovery": codes}


@router.delete("/security/sessions/{sid}")
def end(sid: str, u=Depends(authenticated), db=Depends(session)):
    if not db.execute(
        delete(Login).where(Login.id == sid, Login.owner == u.id)
    ).rowcount:
        raise HTTPException(404, "Session not found")
    record(db, u.id, "session revoked")
    db.commit()
    return {"ok": True}


@router.post("/security/logout-all")
def end_all(u=Depends(authenticated), db=Depends(session)):
    revoke(db, u.id)
    record(db, u.id, "all sessions revoked")
    db.commit()
    return {"ok": True}
