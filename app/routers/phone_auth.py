import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models import PhoneAuthCode, User
from ..security import SECRET, admin_user, enforce_rate_limit, make_token, pwd
from ..sms import normalize_gh_phone, send_sms, sms_balance
from ..schema import check_password_strength
from ..terms import TERMS_VERSION

router = APIRouter(prefix="/auth/phone", tags=["phone-auth"])
admin_router = APIRouter(prefix="/admin/sms", tags=["admin-sms"])
MAX_ATTEMPTS = 5
PLACEHOLDER_DOMAIN = "@phone.knustmart.site"


def _placeholder_email(phone: str) -> str:
    return f"p{phone[1:]}{PLACEHOLDER_DOMAIN}"


def _code_hash(phone: str, purpose: str, code: str) -> str:
    return hmac.new(
        SECRET.encode(),
        f"{phone}:{purpose}:{code}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _phone(raw: str) -> str:
    try:
        return normalize_gh_phone(raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def _limit_sms(db: AsyncSession, request: Request, phone: str) -> None:
    await enforce_rate_limit(db, "phone_sms_phone", [phone], 3, 15 * 60)
    await enforce_rate_limit(db, "phone_sms_ip", [_client_ip(request)], 10, 60 * 60)
    try:
        daily_limit = int(os.environ.get("SMS_DAILY_LIMIT", "200"))
    except ValueError as exc:
        raise RuntimeError("SMS_DAILY_LIMIT must be a positive integer.") from exc
    if daily_limit < 1:
        raise RuntimeError("SMS_DAILY_LIMIT must be a positive integer.")
    await enforce_rate_limit(db, "phone_sms_daily", ["sitewide"], daily_limit, 24 * 60 * 60)


async def _issue_code(
    db: AsyncSession, request: Request, phone: str, purpose: str, body: str
) -> None:
    await _limit_sms(db, request, phone)
    code = f"{secrets.randbelow(1_000_000):06d}"
    await db.execute(
        delete(PhoneAuthCode).where(
            PhoneAuthCode.phone_number == phone,
            PhoneAuthCode.purpose == purpose,
        )
    )
    db.add(PhoneAuthCode(
        phone_number=phone,
        purpose=purpose,
        code_hash=_code_hash(phone, purpose, code),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        attempts=0,
    ))
    await db.commit()
    try:
        send_sms(phone, body.format(code=code))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


async def _check_code(
    db: AsyncSession, phone: str, purpose: str, code: str
) -> PhoneAuthCode:
    record = (await db.execute(
        select(PhoneAuthCode)
        .where(
            PhoneAuthCode.phone_number == phone,
            PhoneAuthCode.purpose == purpose,
        )
        .with_for_update()
    )).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if record is None or record.expires_at.replace(tzinfo=timezone.utc) < now:
        raise HTTPException(400, "Code expired. Request a new one.")
    if record.attempts >= MAX_ATTEMPTS:
        raise HTTPException(429, "Too many attempts. Request a new code.")
    if not hmac.compare_digest(record.code_hash, _code_hash(phone, purpose, code)):
        record.attempts += 1
        await db.commit()
        raise HTTPException(400, "Incorrect code.")
    return record


class PhoneStartIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=32)
    password: str = Field(min_length=8, max_length=72)
    terms_accepted: bool
    terms_version: str = Field(min_length=1, max_length=32)
    visitor_id: str | None = Field(default=None, max_length=64)
    signup_source: str | None = Field(default=None, max_length=80)
    signup_medium: str | None = Field(default=None, max_length=80)
    signup_campaign: str | None = Field(default=None, max_length=120)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Enter your full name.")
        return value

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        return check_password_strength(value)

    @field_validator("terms_accepted")
    @classmethod
    def accepted_terms(cls, value: bool) -> bool:
        if not value:
            raise ValueError("You must accept the Terms and Conditions.")
        return value

    @field_validator("terms_version")
    @classmethod
    def current_terms(cls, value: str) -> str:
        if value != TERMS_VERSION:
            raise ValueError("The Terms and Conditions have changed. Please review and accept them.")
        return value


class PhoneIn(BaseModel):
    phone: str = Field(min_length=8, max_length=32)


class PhoneVerifyIn(PhoneIn):
    code: str = Field(pattern=r"^\d{6}$")


class PhoneLoginIn(PhoneIn):
    password: str = Field(min_length=1, max_length=72)


class PhoneResetIn(PhoneIn):
    code: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        return check_password_strength(value)


class SmsTestIn(BaseModel):
    phone: str = Field(min_length=8, max_length=32)


@router.post("/start", status_code=201)
async def start(data: PhoneStartIn, request: Request, db: AsyncSession = Depends(get_db)):
    phone = _phone(data.phone)
    email = _placeholder_email(phone)
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:phone)::bigint)").bindparams(phone=phone))
    phone_digits = phone[1:]
    existing = await db.scalar(select(User).where(or_(
        User.email == email,
        User.phone_number == phone,
        func.regexp_replace(User.phone_number, "[^0-9]", "", "g").in_(
            [phone_digits, f"0{phone[4:]}"]
        ),
    )))
    if existing is not None:
        raise HTTPException(409, "An account with this phone number already exists.")

    user = User(
        full_name=data.full_name.strip(),
        email=email,
        password_hash=pwd.hash(data.password),
        user_type="external",
        phone_number=phone,
        is_email_verified=False,
        is_verified=False,
        terms_accepted_at=datetime.now(timezone.utc),
        terms_version=TERMS_VERSION,
        signup_visitor_id=(data.visitor_id or "").strip().lower()[:64] or None,
        signup_source=(data.signup_source or "direct").strip().lower()[:80] or "direct",
        signup_medium=(data.signup_medium or "none").strip().lower()[:80] or "none",
        signup_campaign=(data.signup_campaign or "").strip().lower()[:120] or None,
    )
    db.add(user)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await _issue_code(db, request, phone, "signup", "Your KNUST Mart verification code is {code}. It expires in 5 minutes.")
    return {"detail": "Verification code sent."}


@router.post("/resend")
async def resend(data: PhoneIn, request: Request, db: AsyncSession = Depends(get_db)):
    phone = _phone(data.phone)
    user = await db.scalar(select(User).where(User.email == _placeholder_email(phone)))
    if user is not None and user.phone_verified_at is None:
        await _issue_code(db, request, phone, "signup", "Your KNUST Mart verification code is {code}. It expires in 5 minutes.")
    return {"detail": "If the account can be verified, a new code was sent."}


@router.post("/verify")
async def verify(data: PhoneVerifyIn, db: AsyncSession = Depends(get_db)):
    phone = _phone(data.phone)
    record = await _check_code(db, phone, "signup", data.code)
    user = await db.scalar(select(User).where(User.email == _placeholder_email(phone)))
    if user is None or user.phone_number != phone:
        raise HTTPException(400, "Verification code is invalid.")
    user.phone_verified_at = datetime.now(timezone.utc)
    user.is_email_verified = True
    user.is_verified = True
    await db.delete(record)
    await db.commit()
    return {"access_token": make_token(user.email), "user_type": user.user_type}


@router.post("/login")
async def login(data: PhoneLoginIn, request: Request, db: AsyncSession = Depends(get_db)):
    phone = _phone(data.phone)
    await enforce_rate_limit(db, "phone_login", [phone, f"ip:{_client_ip(request)}"], 10, 15 * 60)
    user = await db.scalar(select(User).where(User.email == _placeholder_email(phone)))
    if user is None or not pwd.verify(data.password, user.password_hash):
        raise HTTPException(401, "Phone number or password is incorrect.")
    if user.phone_verified_at is None:
        raise HTTPException(403, "Verify your phone number first.")
    if user.is_banned:
        return {
            "access_token": make_token({"sub": user.email, "scope": "appeal"}),
            "scope": "appeal",
        }
    return {"access_token": make_token(user.email)}


@router.post("/forgot")
async def forgot(data: PhoneIn, request: Request, db: AsyncSession = Depends(get_db)):
    phone = _phone(data.phone)
    await enforce_rate_limit(db, "phone_password_reset", [phone], 3, 15 * 60)
    user = await db.scalar(select(User).where(
        User.email == _placeholder_email(phone),
        User.phone_verified_at.is_not(None),
    ))
    if user is not None:
        await _issue_code(db, request, phone, "password_reset", "Your KNUST Mart password reset code is {code}. It expires in 5 minutes.")
    return {"detail": "If that account exists, a reset code was sent."}


@router.post("/reset")
async def reset(data: PhoneResetIn, db: AsyncSession = Depends(get_db)):
    phone = _phone(data.phone)
    await enforce_rate_limit(db, "phone_password_reset_verify", [phone], 10, 15 * 60)
    record = await _check_code(db, phone, "password_reset", data.code)
    user = await db.scalar(select(User).where(
        User.email == _placeholder_email(phone),
        User.phone_verified_at.is_not(None),
    ))
    if user is None:
        raise HTTPException(400, "Code expired. Request a new one.")
    user.password_hash = pwd.hash(data.new_password)
    await db.delete(record)
    await db.commit()
    return {"detail": "Password updated. You can sign in now."}


@admin_router.get("/balance")
async def balance(_: User = Depends(admin_user)):
    try:
        return sms_balance()
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


@admin_router.post("/test")
async def test_sms(
    data: SmsTestIn,
    request: Request,
    _: User = Depends(admin_user),
    db: AsyncSession = Depends(get_db),
):
    phone = _phone(data.phone)
    await _limit_sms(db, request, phone)
    try:
        send_sms(phone, "KNUST Mart SMS test: your messaging setup is working.")
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"detail": "Test SMS sent."}
