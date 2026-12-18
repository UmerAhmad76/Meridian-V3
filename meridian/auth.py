import os
import secrets
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from meridian.accounts import (
    Account,
    Audit,
    Login,
    Recovery,
    Store,
    access_user,
    allowed,
    digest,
    matches,
    now,
    ph,
    record,
    reset_code,
    revoke,
    session,
    tokens,
)
from meridian.platform.identity import authenticated, check_otp, enforce, factors, mail

router = APIRouter(prefix="/api")
DB = Depends(session)
dummy = ph.hash(secrets.token_urlsafe(32))


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Mail(Payload):
    email: EmailStr


class Credentials(Mail):
    password: str = Field(min_length=12, max_length=128)


class LoginInput(Credentials):
    otp: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9_-]*$")


class Register(Credentials):
    name: str = Field(min_length=1, max_length=70, pattern=r"\S")


class Reset(Payload):
    code: str = Field(min_length=32, max_length=100)
    password: str = Field(min_length=12, max_length=128)


class Profile(Payload):
    name: str = Field(min_length=1, max_length=70, pattern=r"\S")


class Password(Payload):
    current: str = Field(max_length=128)
    password: str = Field(min_length=12, max_length=128)


class Permission(Payload):
    active: bool
    admin: bool


def user(req: Request, db=DB):
    u = access_user(db, req.cookies.get("access"))
    if not u:
        raise HTTPException(401, "Please sign in")
    return enforce(u, db)


def admin(u=Depends(user)):
    if not u.admin:
        raise HTTPException(403, "Administrator access required")
    return u


@router.post("/auth/register", status_code=201)
def register(data: Register, response: Response, tasks: BackgroundTasks, db=DB):
    u = Account(
        email=str(data.email).lower(),
        name=data.name.strip(),
        password=ph.hash(data.password),
    )
    db.add(u)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "Unable to create this account") from e
    record(db, u.id, "registered")
    if os.getenv("SMTP_HOST"):
        tasks.add_task(mail, u.id)
    return tokens(db, u, response)


@router.post("/auth/login")
def login(data: LoginInput, response: Response, db=DB):
    email = str(data.email).lower()
    if not allowed("login:" + email, 10):
        raise HTTPException(429, "Please wait before retrying")
    u = db.scalar(select(Account).where(Account.email == email).with_for_update())
    valid = matches(data.password, u.password if u else dummy)
    if not u or not valid or not u.active or (u.locked and u.locked > now()):
        if u and (not u.locked or u.locked <= now()):
            u.failures += 1
            if u.failures >= 5:
                u.locked = now() + timedelta(minutes=10)
                u.failures = 0
        record(db, u.id if u else None, "login rejected")
        db.commit()
        raise HTTPException(
            401, "Invalid credentials or temporarily unavailable account"
        )
    f = factors(db, u.id)
    if f["otp"] and not check_otp(db, u.id, f, data.otp):
        record(db, u.id, "second factor rejected")
        db.commit()
        raise HTTPException(
            401, "Enter a fresh authenticator code or unused recovery code"
        )
    u.locked = None
    u.failures = 0
    if ph.check_needs_rehash(u.password):
        u.password = ph.hash(data.password)
    record(db, u.id, "signed in")
    return tokens(db, u, response)


@router.post("/auth/refresh")
def refresh(req: Request, response: Response, db=DB):
    s = db.scalar(
        select(Login)
        .where(
            Login.digest == digest(req.cookies.get("refresh", "")),
            Login.expires > now(),
        )
        .with_for_update()
    )
    if not s:
        old = db.execute(
            text(
                "select login_id from spent_tokens where digest=:d and used_at<now()-interval '5 seconds'"
            ),
            {"d": digest(req.cookies.get("refresh", ""))},
        ).scalar()
        if old:
            owner = db.scalar(
                delete(Login).where(Login.id == old).returning(Login.owner)
            )
            if owner:
                record(db, owner, "refresh token reuse")
            db.commit()
        raise HTTPException(401, "Sign in again")
    db.execute(
        text("insert into spent_tokens(digest,login_id) values(:d,:id)"),
        {"d": s.digest, "id": s.id},
    )
    u = db.get(Account, s.owner)
    if not u.active:
        raise HTTPException(401, "Account unavailable")
    return tokens(db, u, response, s)


@router.post("/auth/logout")
def logout(req: Request, response: Response, db=DB):
    uid = db.scalar(
        delete(Login)
        .where(Login.digest == digest(req.cookies.get("refresh", "")))
        .returning(Login.owner)
    )
    if uid:
        record(db, uid, "signed out")
    db.commit()
    for key in ["access", "refresh"]:
        response.delete_cookie(key)
    return {"ok": True}


def deliver(email):
    if not os.getenv("SMTP_HOST"):
        return
    with Store.begin() as db:
        u = db.scalar(
            select(Account)
            .where(Account.email == email, Account.active)
            .with_for_update()
        )
        if not u:
            return
        code = reset_code(db, u.id)
        record(db, u.id, "recovery requested")
    msg = EmailMessage()
    msg["To"] = email
    msg["From"] = os.environ["SMTP_FROM"]
    msg["Subject"] = "Meridian password reset"
    msg.set_content(
        "Your single-use code expires in 15 minutes.\n"
        + code
        + "\nIgnore this message if you did not request it."
    )
    with smtplib.SMTP(
        os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10
    ) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


@router.post("/auth/forgot", status_code=202)
def forgot(data: Mail, tasks: BackgroundTasks):
    email = str(data.email).lower()
    if allowed("reset:" + email, 2):
        tasks.add_task(deliver, email)
    return {"email_enabled": bool(os.getenv("SMTP_HOST"))}


@router.post("/auth/reset")
def reset(data: Reset, db=DB):
    uid = db.scalar(select(Recovery.owner).where(Recovery.digest == digest(data.code)))
    u = db.get(Account, uid, with_for_update=True) if uid else None
    r = db.get(Recovery, uid, with_for_update=True) if u else None
    if (
        not r
        or r.expires <= now()
        or not secrets.compare_digest(r.digest, digest(data.code))
        or not u.active
    ):
        raise HTTPException(400, "Invalid or expired recovery code")
    u.password = ph.hash(data.password)
    u.failures = 0
    u.locked = None
    revoke(db, u.id)
    record(db, u.id, "password reset")
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(u=Depends(authenticated)):
    return u.public()


@router.patch("/me")
def edit(data: Profile, u=Depends(user), db=DB):
    u.name = data.name.strip()
    record(db, u.id, "profile updated")
    db.commit()
    return u.public()


@router.post("/me/password")
def change(data: Password, u=Depends(user), db=DB):
    db.refresh(u, with_for_update=True)
    if not matches(data.current, u.password):
        raise HTTPException(400, "Incorrect current password")
    u.password = ph.hash(data.password)
    revoke(db, u.id)
    record(db, u.id, "password changed")
    db.commit()
    return {"ok": True}


@router.get("/admin/users")
def users(page: int = 0, q: str = "", a=Depends(admin), db=DB):
    return [
        u.public()
        for u in db.scalars(
            select(Account)
            .where(Account.email.icontains(q[:100], autoescape=True))
            .order_by(Account.created.desc())
            .limit(20)
            .offset(max(0, page) * 20)
        )
    ]


@router.patch("/admin/users/{uid}")
def permission(uid: str, data: Permission, a=Depends(admin), db=DB):
    if uid == a.id:
        raise HTTPException(409, "Cannot change your own privileges")
    u = db.get(Account, uid, with_for_update=True)
    if not u:
        raise HTTPException(404, "Unknown user")
    u.admin, u.active = data.admin, data.active
    revoke(db, uid)
    record(db, a.id, f"admin={u.admin} active={u.active}", uid)
    db.commit()
    return u.public()


@router.get("/admin/audit")
def audit(page: int = 0, a=Depends(admin), db=DB):
    return [
        dict(
            id=r.id, action=r.action, target=r.target, actor=r.actor, created=r.created
        )
        for r in db.scalars(
            select(Audit).order_by(Audit.id.desc()).offset(max(0, page) * 30).limit(30)
        )
    ]
