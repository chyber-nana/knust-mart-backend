"""Opening hours for food sellers. Ghana is on GMT all year, so UTC clock time is local time.

Applies only to listings in the "Food & Snacks" category. Everything else can be ordered any time.
"""
from datetime import datetime, timezone

FOOD_CATEGORY = "Food & Snacks"
DEFAULT_OPEN = "08:00"
DEFAULT_CLOSE = "22:00"
HARD_CLOSE = "22:00"          # the marketplace never takes food orders after 10pm
LAST_ORDER_MINUTES = 20       # stop taking orders this long before closing so prep and delivery can finish


def to_minutes(value: str) -> int:
    """'HH:MM' -> minutes since midnight. Raises ValueError on anything else."""
    hours, minutes = value.strip().split(":")
    h, m = int(hours), int(minutes)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError("bad time")
    return h * 60 + m


def label(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h % 12 or 12}:{m:02d} {'am' if h < 12 else 'pm'}"


def shop_hours(user) -> tuple[int, int]:
    opens = to_minutes(user.shop_open_time or DEFAULT_OPEN)
    closes = min(to_minutes(user.shop_close_time or DEFAULT_CLOSE), to_minutes(HARD_CLOSE))
    return opens, closes


def ordering_status(user, product=None, now: datetime | None = None) -> dict:
    """Can buyers order from this seller right now? `message` is shown to buyers when not."""
    opens, closes = shop_hours(user)
    base = {"opens_at": label(opens), "closes_at": label(closes), "open_time": f"{opens // 60:02d}:{opens % 60:02d}",
            "close_time": f"{closes // 60:02d}:{closes % 60:02d}"}
    if product is not None and product.category != FOOD_CATEGORY:
        return {**base, "open": True, "paused": False, "message": None}
    now = now or datetime.now(timezone.utc)
    current = now.hour * 60 + now.minute
    paused = (user.shop_paused_on or "") == now.date().isoformat()
    if paused:
        return {**base, "open": False, "paused": True, "message": f"This shop has paused orders for today. Opens again tomorrow at {label(opens)}."}
    if current < opens:
        return {**base, "open": False, "paused": False, "message": f"Closed right now. Opens at {label(opens)}."}
    if current >= closes - LAST_ORDER_MINUTES:
        return {**base, "open": False, "paused": False, "message": f"Not taking more orders tonight. Opens tomorrow at {label(opens)}."}
    af, au = getattr(product, "available_from", None), getattr(product, "available_until", None)
    if af and au and not (to_minutes(af) <= current < to_minutes(au)):
        return {**base, "open": False, "paused": False, "message": f"{product.title} is only served from {label(to_minutes(af))} to {label(to_minutes(au))}."}
    return {**base, "open": True, "paused": False, "message": None}

PAYOUT_LABEL = "10:30pm"


def payout_cutoff(now=None):
    """Food sales delivered before this moment today are paid out tonight; later ones wait for tomorrow night."""
    now = now or datetime.now(timezone.utc)
    return now.replace(hour=22, minute=30, second=0, microsecond=0)