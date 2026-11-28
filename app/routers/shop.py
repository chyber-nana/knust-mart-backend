from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..hours import HARD_CLOSE, ordering_status, to_minutes
from ..models import User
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