import logging
import os
import re

import httpx


logger = logging.getLogger("knustmart.sms")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

MNOTIFY_URL = "https://api.mnotify.com/api/sms/quick"
MNOTIFY_BALANCE_URL = "https://api.mnotify.com/api/balance/sms"


def normalize_gh_phone(raw: str) -> str:
    if not re.fullmatch(r"\+?[0-9][0-9 ()-]*", raw.strip()):
        raise ValueError("Enter a valid Ghana mobile number.")
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("233"):
        digits = digits[3:]
    elif digits.startswith("0"):
        digits = digits[1:]
    if not re.fullmatch(r"(?:2[0-9]|5[0-9])[0-9]{7}", digits):
        raise ValueError("Enter a valid Ghana mobile number.")
    return f"+233{digits}"


def _api_key() -> str | None:
    return os.environ.get("MNOTIFY_API_KEY") or None


def send_sms(phone: str, message: str) -> None:
    key = _api_key()
    if not key:
        logger.info("[SMS simulation] to=%s message=%s", phone, message)
        return

    try:
        response = httpx.post(
            MNOTIFY_URL,
            params={"key": key},
            json={
                "recipient": [phone],
                "sender": os.environ.get("MNOTIFY_SENDER_ID", "KNUSTmart"),
                "message": message,
                "is_schedule": False,
                "schedule_date": "",
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        logger.error("mNotify SMS request failed: error=%s", type(exc).__name__)
        raise RuntimeError("SMS provider request failed.") from None

    if response.status_code >= 400:
        message = response.text[:300].replace(key, "[redacted]")
        logger.error(
            "mNotify rejected SMS: http=%s code=%s msg=%s",
            response.status_code,
            response.headers.get("content-type", "unknown"),
            message,
        )
        raise RuntimeError("SMS provider rejected the message.")

    try:
        result = response.json()
    except ValueError:
        return
    if isinstance(result, dict) and result.get("status") in (False, "error", "failed", "failure"):
        message = str(result.get("message", result.get("msg", "unknown"))).replace(key, "[redacted]")
        logger.error(
            "mNotify rejected SMS: http=%s code=%s msg=%s",
            response.status_code,
            result.get("code", "unknown"),
            message[:300],
        )
        raise RuntimeError("SMS provider rejected the message.")


def sms_balance() -> dict:
    key = _api_key()
    if not key:
        return {"configured": False, "detail": "MNOTIFY_API_KEY is not configured."}
    try:
        response = httpx.get(
            MNOTIFY_BALANCE_URL,
            params={"key": key},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        logger.error("mNotify balance request failed: error=%s", type(exc).__name__)
        raise RuntimeError("SMS provider request failed.") from None
    if response.status_code >= 400:
        logger.error("mNotify balance request failed: http=%s", response.status_code)
        raise RuntimeError("SMS provider rejected the balance request.")
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError("SMS provider returned an invalid balance response.") from exc
