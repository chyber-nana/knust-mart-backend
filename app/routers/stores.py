import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..billing import (
    CURRENCY, PURPOSE_STORE, claim_free_slot, free_slots_left, new_reference,
    paystack_initialize, store_fee_pesewas, apply_store_details,
)
from ..db import get_db
from ..models import Delivery, Payment, Product, User
from ..notifications import add_notification
from ..security import get_verified_user
from ..stock import ACTIVE_ORDER
from ..terms import TERMS_VERSION

router = APIRouter(prefix="/stores", tags=["stores"])


class ActivateIn(BaseModel):
    store_name: str = Field(min_length=2, max_length=80)
    hostel_or_business_address: str | None = Field(default=None, max_length=120)
    phone_number: str = Field(max_length=32, pattern=r"^\+?[0-9][0-9 ()-]{5,30}$")
    business_terms_accepted: bool
    business_terms_version: str = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def validate_business_terms(self):
        if not self.business_terms_accepted:
            raise ValueError("You must accept the Business Terms to create a business.")
        if self.business_terms_version != TERMS_VERSION:
            raise ValueError("The Business Terms have changed. Please review and accept the current version.")
        return self


@router.get("/activation")
async def activation_status(user: User = Depends(get_verified_user), db: AsyncSession = Depends(get_db)):
    return {
        "active": user.store_live,
        "activation_type": user.store_activation_type,
        "free_slots_left": await free_slots_left(db),
        "fee": store_fee_pesewas(user.user_type) / 100,
        "currency": CURRENCY,
    }


@router.delete("/me")
async def delete_business(user: User = Depends(get_verified_user), db: AsyncSession = Depends(get_db)):
    if user.store_activated_at is None:
        raise HTTPException(404, "You do not have a business account to delete.")
    pending = await db.scalar(
        select(func.count(Delivery.id))
        .join(Product, Product.id == Delivery.product_id)
        .where(Product.seller_id == user.id, Delivery.status.in_(ACTIVE_ORDER))
    )
    if pending:
        raise HTTPException(
            409,
            "You cannot delete your business while you have a pending order. Complete or resolve those orders first.",
        )
    await db.execute(
        update(Product)
        .where(Product.seller_id == user.id, Product.status == "active")
        .values(status="sold")
    )
    user.store_activated_at = None
    user.store_activation_type = None
    user.store_suspended_at = None
    user.store_name = None
    user.store_bio = None
    user.logo_url = None
    user.banner_url = None
    await db.commit()
    return {"deleted": True}
