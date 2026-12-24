from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field

from ..db import get_db
from ..models import Notification, User
from ..realtime import user_event_stream
from ..security import current_user, admin_user

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("/stream")
async def stream_notifications(
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = user.id
    await db.close()  # free the connection before the long stream starts
    return await user_event_stream(request, user_id)


@router.get("")
async def list_notifications(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    unread_count = await db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == user.id,
            Notification.read_at.is_(None),
        )
    )
    items = (await db.scalars(
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(50)
    )).all()
    return {
        "unread_count": unread_count or 0,
        "items": [{
            "id": item.id,
            "type": item.notification_type,
            "title": item.title,
            "body": item.body,
            "link": item.link,
            "created_at": item.created_at.isoformat(),
            "read_at": item.read_at.isoformat() if item.read_at else None,
        } for item in items],
    }


@router.patch("/{notification_id}/read")
async def mark_read(
    notification_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user.id)
        .values(read_at=datetime.now(timezone.utc))
    )
    if result.rowcount == 0:
        raise HTTPException(404, "Notification not found.")
    await db.commit()
    return {"ok": True}


@router.post("/read-all")
async def mark_all_read(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    await db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return {"ok": True}


class AdminBroadcastIn(BaseModel):
    title: str = Field(min_length=2, max_length=100)
    body: str = Field(min_length=2, max_length=500)
    link: str | None = Field(default=None, max_length=500)


@router.post("/admin/broadcast")
async def admin_broadcast(
    data: AdminBroadcastIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Send an announcement to all eligible accounts; subscribed devices also receive push."""
    title = data.title.strip()
    body = data.body.strip()
    link = (data.link or "").strip() or None
    if not title or not body:
        raise HTTPException(422, "Add both a title and a message.")
    if link and (not link.startswith("/") or link.startswith("//")):
        raise HTTPException(422, "Use an internal KNUST Mart link beginning with a single slash.")
    recipients = (await db.scalars(
        select(User).where(
            User.is_email_verified.is_(True),
            or_(User.user_type != "student", User.is_verified_student.is_(True)),
            User.is_banned.is_(False),
            User.anonymized_at.is_(None),
        )
    )).all()
    for recipient in recipients:
        db.add(Notification(
            user_id=recipient.id,
            notification_type="admin_announcement",
            title=title,
            body=body,
            link=link,
        ))
    await db.commit()
    return {"sent": len(recipients)}


class ProductPromotionPreferenceIn(BaseModel):
    enabled: bool


@router.get("/preferences/product-promotions")
async def get_product_promotion_preference(user: User = Depends(current_user)):
    return {"enabled": bool(user.receive_product_promotions)}


@router.patch("/preferences/product-promotions")
async def set_product_promotion_preference(
    data: ProductPromotionPreferenceIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    user.receive_product_promotions = data.enabled
    await db.commit()
    return {"enabled": user.receive_product_promotions}
