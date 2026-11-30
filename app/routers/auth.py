import hashlib
import hmac
import os
import secrets
from html import escape
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
import re
from sqlalchemy.exc import IntegrityError
from ..db import get_db
from ..mailer import send_email
from ..models import EmailVerification, PasswordReset, User, UserBadge
from ..notifications import add_notification
from ..schema import UserRegisterSchema as RegisterIn, check_password_strength
from ..terms import TERMS_VERSION
from ..security import SECRET, current_user, enforce_rate_limit, make_token, pwd

router = APIRouter(prefix="/auth", tags=["auth"])
MAX_ATTEMPTS = 5

class LoginIn(BaseModel):
    email: EmailStr
    password: str

class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        return check_password_strength(value)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    email: EmailStr
    otp_code: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        return check_password_strength(value)

class VerifyIn(BaseModel):
    email: EmailStr
    otp_code: str = Field(pattern=r"^\d{6}$")

class VerifyLinkIn(BaseModel):
    verification_token: str = Field(min_length=32, max_length=128)

class ResendIn(BaseModel):
    email: EmailStr

def rate_limit_subjects(request: Request, email: str) -> list[str]:
    return [f"email:{email}"]

async def issue_otp(db: AsyncSession, email: str) -> None:
    await db.execute(delete(EmailVerification).where(EmailVerification.email == email))
    code = f"{secrets.randbelow(10**6):06d}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        raise RuntimeError(f"Cannot issue a verification code for missing user {email}.")
    user.is_verified = False
    user.is_email_verified = False
    user.otp_code = code
    user.otp_expires_at = expires_at
    db.add(EmailVerification(email=email, otp_code=code, expires_at=expires_at))
    await db.commit()
    send_email(
        to=email,
        subject="KNUST Mart - Verify Your Student Email",
        body=f"Your verification code is: {code}. It expires in 10 minutes.",
        html_body=f"<p>Your verification code is: <strong>{code}</strong></p>",
    )


async def issue_email_link(db: AsyncSession, email: str) -> None:
    frontend_url = os.environ.get("FRONTEND_URL")
    if not frontend_url:
        raise RuntimeError("Set FRONTEND_URL in backend/.env")
    token = secrets.token_urlsafe(32)
    await db.execute(delete(EmailVerification).where(EmailVerification.email == email))
    db.add(EmailVerification(
        email=email,
        otp_code=None,
        verification_token=token,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    ))
    await db.commit()
    link = f"{frontend_url.rstrip('/')}/verify?token={token}"
    send_email(
        email,
        "Verify your KNUST Mart email",
        f"Confirm your email address: {link}\nThis link expires in 24 hours.",
        html_body=(
            "<p>Confirm your email address to finish creating your KNUST Mart account.</p>"
            f'<p><a href="{escape(link, quote=True)}">Verify email address</a></p>'
            "<p>This link expires in 24 hours.</p>"
        ),
    )


def _attribution(data) -> tuple[str | None, str | None, str | None, str | None]:
    """Which visitor and campaign brought this sign-up (anonymous marketing attribution)."""
    tidy = lambda value, n=80: ((value or "").strip().lower()[:n] or None)  # noqa: E731
    return (tidy(data.visitor_id, 64), tidy(data.signup_source) or "direct", tidy(data.signup_medium) or "none", tidy(data.signup_campaign, 120))


@router.post("/register", status_code=201)
async def register(data: RegisterIn, db: AsyncSession = Depends(get_db)):
    email = data.email.lower()
    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing and existing.is_email_verified:
        raise HTTPException(409, "An account with this email already exists.")
    if existing:
        # Never verified, so nobody has proven they own this address. Let the sign-up be retried
        # (a typo'd or abandoned attempt must not lock the real owner out); a code is still required.
        existing.full_name, existing.password_hash = data.full_name, pwd.hash(data.password)
        existing.user_type = data.account_type
        existing.phone_number = data.phone_number
        if not existing.signup_visitor_id:
            existing.signup_visitor_id, existing.signup_source, existing.signup_medium, existing.signup_campaign = _attribution(data)
        existing.terms_accepted_at, existing.terms_version = datetime.now(timezone.utc), TERMS_VERSION
        await db.commit()
        await (issue_otp if data.account_type == "student" else issue_email_link)(db, email)
        return {"detail": "Verification instructions sent."}
    await db.execute(text("SELECT pg_advisory_xact_lock(70631742)"))
    user = User(full_name=data.full_name, email=email, password_hash=pwd.hash(data.password),
                user_type=data.account_type, phone_number=data.phone_number, hostel_or_business_address=data.hostel_or_business_address,
                terms_accepted_at=datetime.now(timezone.utc), terms_version=TERMS_VERSION)
    user.signup_visitor_id, user.signup_source, user.signup_medium, user.signup_campaign = _attribution(data)
    db.add(user)
    await db.flush()
    registered_count = await db.scalar(select(func.count(User.id)))
    if registered_count is not None and registered_count <= 10:
        db.add(UserBadge(user_id=user.id, badge_key="pioneer"))
    add_notification(
        db, user.id, "account_created", "Account created",
        "Verify your email address to finish setting up your account.",
        f"/verify?email={email}" if data.account_type == "student" else "/login",
    )
    await db.commit()
    if data.account_type == "student":
        await issue_otp(db, email)
    else:
        await issue_email_link(db, email)
    return {"detail": "Verification instructions sent."}

async def verify_otp(email: str, code: str, request: Request, db: AsyncSession):
    email = email.lower()
    await enforce_rate_limit(
        db, "otp_verify", rate_limit_subjects(request, email), 10, 15 * 60
    )
    rec = (await db.execute(select(EmailVerification).where(EmailVerification.email == email))).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if (
        not rec
        or not rec.otp_code
        or rec.expires_at.replace(tzinfo=timezone.utc) < now
    ):
        raise HTTPException(400, "Code expired. Request a new one.")
    if rec.attempts >= MAX_ATTEMPTS:
        raise HTTPException(429, "Too many attempts. Request a new code.")
    if not secrets.compare_digest(rec.otp_code, code):
        rec.attempts += 1
        await db.commit()
        raise HTTPException(400, "Incorrect code.")
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        raise HTTPException(400, "Verification code is invalid.")
    if not user.otp_code or not secrets.compare_digest(user.otp_code, code):
        raise HTTPException(400, "Verification code is invalid.")
    if (
        user.otp_expires_at is None
        or user.otp_expires_at.replace(tzinfo=timezone.utc) < now
    ):
        raise HTTPException(400, "Code expired. Request a new one.")
    user.is_email_verified = True
    user.is_verified_student = user.user_type == "student"
    user.is_verified = True
    user.otp_code = None
    user.otp_expires_at = None
    add_notification(
        db, user.id, "account_verified", "Email verified",
        "Your KNUST Mart account is ready to use.", "/",
    )
    await db.delete(rec)
    await db.commit()
    return {"access_token": make_token(user.email), "user_type": user.user_type}


@router.post("/verify")
async def verify(data: VerifyIn, request: Request, db: AsyncSession = Depends(get_db)):
    return await verify_otp(data.email, data.otp_code, request, db)


@router.post("/verify-email")
async def verify_email(
    email: EmailStr,
    request: Request,
    code: str = Query(pattern=r"^\d{6}$"),
    db: AsyncSession = Depends(get_db),
):
    return await verify_otp(str(email), code, request, db)

@router.post("/verify-link")
async def verify_link(data: VerifyLinkIn, db: AsyncSession = Depends(get_db)):
    rec = (await db.execute(
        select(EmailVerification).where(
            EmailVerification.verification_token == data.verification_token
        )
    )).scalar_one_or_none()
    if not rec or rec.expires_at < datetime.now(timezone.utc):
        raise HTTPException(400, "Verification link expired or invalid. Request a new one.")
    user = (await db.execute(select(User).where(User.email == rec.email))).scalar_one_or_none()
    if user is None:
        raise HTTPException(400, "Verification link expired or invalid. Request a new one.")
    user.is_email_verified = True
    user.is_verified = True
    add_notification(
        db, user.id, "account_verified", "Email verified",
        "Your KNUST Mart account is ready to use.", "/",
    )
    await db.delete(rec)
    await db.commit()
    return {"access_token": make_token(user.email), "user_type": user.user_type}


class ChangeEmailIn(BaseModel):
    email: EmailStr
    password: str
    new_email: EmailStr


@router.post("/change-email")
async def change_email(data: ChangeEmailIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Fix a mistyped address on an account that has not been verified yet."""
    old, new = data.email.lower(), data.new_email.lower()
    await enforce_rate_limit(db, "change_email", rate_limit_subjects(request, old), 5, 60 * 60)
    user = (await db.execute(select(User).where(User.email == old))).scalar_one_or_none()
    if user is None or user.is_email_verified or not pwd.verify(data.password, user.password_hash):
        raise HTTPException(400, "We couldn't change that email. Check your password, or register again.")
    if old != new and (await db.execute(select(User.id).where(User.email == new))).first():
        raise HTTPException(409, "An account with that email already exists.")
    allowed = ("@st.knust.edu.gh", "@idl.knust.edu.gh")
    is_student = new.endswith(allowed)
    await db.execute(delete(EmailVerification).where(EmailVerification.email == old))
    user.email, user.user_type = new, "student" if is_student else "external"
    await db.commit()
    await (issue_otp if is_student else issue_email_link)(db, new)
    return {"detail": "Verification instructions sent.", "email": new, "account_type": user.user_type}


@router.post("/resend")
async def resend(data: ResendIn, request: Request, db: AsyncSession = Depends(get_db)):
    email = data.email.lower()
    await enforce_rate_limit(
        db, "otp_resend", rate_limit_subjects(request, email), 3, 60 * 60
    )
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user and not user.is_email_verified:
        if user.user_type == "student":
            await issue_otp(db, email)
        else:
            await issue_email_link(db, email)
    return {"detail": "If the account exists, a new code was sent."}

@router.post("/login")
async def login(data: LoginIn, request: Request, db: AsyncSession = Depends(get_db)):
    email = data.email.lower()
    await enforce_rate_limit(
        db, "login", rate_limit_subjects(request, email), 10, 15 * 60
    )
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user or not pwd.verify(data.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect.")
    if not user.is_email_verified:
        raise HTTPException(403, "Verify your email first.")
    if user.is_banned:
        return {
            "access_token": make_token({"sub": user.email, "scope": "appeal"}),
            "scope": "appeal",
        }
    return {"access_token": make_token(user.email)}


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return {"id": str(user.id), "full_name": user.full_name, "user_type": user.user_type,
            "is_courier": user.is_courier, "courier_activated": user.courier_activated_at is not None, "is_verified_student": user.is_verified_student,
            "is_admin": user.is_admin, "store_active": user.store_live,"username": user.username,
            "store_name": user.store_name, "phone_number": user.phone_number,
            "whatsapp_number": user.whatsapp_number,
            "hostel_or_business_address": user.hostel_or_business_address}


@router.post("/change-password")
async def change_password(
    data: ChangePasswordIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    if not pwd.verify(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    if pwd.verify(data.new_password, user.password_hash):
        raise HTTPException(400, "Choose a password different from your current one.")
    user.password_hash = pwd.hash(data.new_password)
    await db.commit()
    return {"detail": "Password updated."}


def _reset_code_hash(email: str, code: str) -> str:
    return hmac.new(SECRET.encode(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


@router.post("/forgot-password")
async def forgot_password(data: ForgotPasswordIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Email a 6-digit reset code. The reply is identical whether or not the account exists."""
    email = data.email.lower()
    await enforce_rate_limit(db, "password_reset", rate_limit_subjects(request, email), 3, 15 * 60)
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is not None and user.is_email_verified:
        code = f"{secrets.randbelow(10**6):06d}"
        await db.execute(delete(PasswordReset).where(PasswordReset.email == email))
        db.add(PasswordReset(
            email=email,
            code_hash=_reset_code_hash(email, code),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        ))
        await db.commit()
        send_email(
            to=email,
            subject="KNUST Mart - Reset your password",
            body=f"Your password reset code is: {code}. It expires in 10 minutes. If you did not ask for this, ignore this email.",
            html_body=f"<p>Your password reset code is: <strong>{code}</strong></p><p>It expires in 10 minutes. If you did not ask for this, ignore this email.</p>",
        )
    return {"detail": "If that account exists, a reset code was sent."}


@router.post("/reset-password")
async def reset_password(data: ResetPasswordIn, request: Request, db: AsyncSession = Depends(get_db)):
    email = data.email.lower()
    await enforce_rate_limit(db, "password_reset_verify", rate_limit_subjects(request, email), 10, 15 * 60)
    rec = (await db.execute(select(PasswordReset).where(PasswordReset.email == email))).scalar_one_or_none()
    if rec is None or rec.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(400, "Code expired. Request a new one.")
    if rec.attempts >= MAX_ATTEMPTS:
        raise HTTPException(429, "Too many attempts. Request a new code.")
    if not hmac.compare_digest(rec.code_hash, _reset_code_hash(email, data.otp_code)):
        rec.attempts += 1
        await db.commit()
        raise HTTPException(400, "Incorrect code.")
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        raise HTTPException(400, "Code expired. Request a new one.")
    user.password_hash = pwd.hash(data.new_password)
    await db.delete(rec)
    await db.commit()
    return {"detail": "Password updated. You can sign in now."}



RESERVED = {"admin", "support", "help", "knust", "knustmart", "mart", "staff",
            "official", "system", "moderator", "courier", "null", "undefined"}


USERNAME_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")


def clean_username(raw: str) -> str:
    name = raw.strip().lstrip("@").lower()
    if not 3 <= len(name) <= 20 or not USERNAME_RE.match(name):
        raise HTTPException(
            422, "Use 3-20 lowercase letters, numbers, underscores or dots. Start with a letter, and no double or trailing dots.")
    if name in RESERVED:
        raise HTTPException(422, "That username is reserved.")
    return name

class UsernameIn(BaseModel):
    username: str


@router.get("/username-available")
async def username_available(name: str = Query(..., max_length=40),
                             user: User = Depends(current_user),
                             db: AsyncSession = Depends(get_db)):
    try:
        n = clean_username(name)
    except HTTPException as e:
        return {"available": False, "reason": e.detail}
    taken = await db.scalar(select(User.id).where(func.lower(User.username) == n, User.id != user.id))
    return {"available": taken is None, "reason": None if taken is None else "Already taken."}


@router.post("/username")
async def set_username(data: UsernameIn, user: User = Depends(current_user),
                       db: AsyncSession = Depends(get_db)):
    if user.username:
        raise HTTPException(409, "Username already set.")
    name = clean_username(data.username)
    if await db.scalar(select(User.id).where(func.lower(User.username) == name)):
        raise HTTPException(409, "Already taken.")
    user.username = name
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Already taken.")
    return {"username": name}
