from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..hours import FOOD_CATEGORY, HARD_CLOSE, ordering_status, payout_cutoff, to_minutes
from ..models import Delivery, Product, User
from ..security import current_user

router = APIRouter(prefix="/shop", tags=["shop"])


class HoursIn(BaseModel):
    open_time: str
    close_time: str


class PauseIn(BaseModel):
    paused: bool


def _seller(user: User) -> User:
    if not user.store_live:
        raise HTTPException(403, "Only sellers with a live shop can set opening hours.")
    return user


@router.get("/hours")
async def get_hours(user: User = Depends(current_user)):
    return ordering_status(_seller(user))


@router.put("/hours")
async def set_hours(data: HoursIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    _seller(user)
    try:
        opens, closes = to_minutes(data.open_time), to_minutes(data.close_time)
    except (ValueError, AttributeError):
        raise HTTPException(422, "Choose a valid time.")
    if closes > to_minutes(HARD_CLOSE):
        raise HTTPException(422, "Food shops close by 10:00 pm.")
    if closes - opens < 60:
        raise HTTPException(422, "Open for at least one hour.")
    user.shop_open_time = f"{opens // 60:02d}:{opens % 60:02d}"
    user.shop_close_time = f"{closes // 60:02d}:{closes % 60:02d}"
    await db.commit()
    return ordering_status(user)


@router.post("/pause")
async def pause_shop(data: PauseIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Stop taking orders for the rest of today (sold out, power cut, closing early). Resets tomorrow."""
    _seller(user)
    user.shop_paused_on = datetime.now(timezone.utc).date().isoformat() if data.paused else None
    await db.commit()
    return ordering_status(user)

@router.get("/dashboard")
async def dashboard(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Numbers for the seller dashboard. Only orders paid through the app count as money."""
    _seller(user)
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    paid = (Product.seller_id == user.id, Delivery.paid_at.is_not(None), Delivery.refunded_at.is_(None))

    async def total(*conditions) -> float:
        value = await db.scalar(
            select(func.coalesce(func.sum(Delivery.item_amount), 0)).join(Product, Product.id == Delivery.product_id).where(*paid, *conditions)
        )
        return float(value or 0)

    sold_today = await total(Delivery.paid_at >= start, Delivery.status.not_in(("cancelled", "failed")))
    cutoff = payout_cutoff()
    orders_today = await db.scalar(
        select(func.count(Delivery.id)).join(Product, Product.id == Delivery.product_id).where(*paid, Delivery.paid_at >= start, Delivery.status.not_in(("cancelled", "failed")))
    )
    has_food = await db.scalar(select(func.count(Product.id)).where(Product.seller_id == user.id, Product.category == FOOD_CATEGORY))
    return {
        "hours": ordering_status(user),
        "has_food": bool(has_food),
        "sold_today": sold_today,
        "orders_today": orders_today or 0,
        "coming_tonight": await total(Delivery.status == "delivered", Delivery.seller_paid_at.is_(None), Delivery.completed_at < cutoff) if datetime.now(timezone.utc) < cutoff else 0.0,
        "coming_tomorrow": await total(Delivery.status == "delivered", Delivery.seller_paid_at.is_(None), Delivery.completed_at >= cutoff) if datetime.now(timezone.utc) < cutoff else await total(Delivery.status == "delivered", Delivery.seller_paid_at.is_(None)),
        "on_the_way": await total(Delivery.status.in_(("pending", "ready_for_pickup", "accepted", "in_transit"))),
        "paid_so_far": await total(Delivery.seller_paid_at.is_not(None)),
    }