import os
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..catalog import CAMPUS_PLACES, CATEGORIES, CONDITIONS, DELIVERY_FEE, FEES, LOCATIONS, OFF_CAMPUS, clean_location
from ..db import get_db
from ..hours import FOOD_CATEGORY, ordering_status, to_minutes
from ..switches import courier_enabled, escrow_enabled
from ..billing import CURRENCY, PURPOSE_PROMOTION, new_reference, paystack_initialize, promotion_fee_pesewas
from ..models import ChatMessage, Delivery, Payment, Product, ProductImage, Review, User
from ..security import get_verified_user
from ..stock import sync_after_stock_edit
from .uploads import is_uploaded_image_url

router = APIRouter(prefix="/products", tags=["products"])

def clean_options(v: list[str] | None) -> list[str]:
    seen, out = set(), []
    for x in (v or []):
        x = x.strip()[:20]
        if x and x.lower() not in seen:
            seen.add(x.lower()); out.append(x)
    return out[:12]

def clean_time(v):
    """'' or None means all day; otherwise it must look like 18:30."""
    if v is None or str(v).strip() == "":
        return None
    v = str(v).strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("Use a time like 18:30.")
    return v


def meal_window(start, end, category):
    """Serving window only applies to food, and needs both times with the start earlier than the end."""
    if category != FOOD_CATEGORY or not start or not end:
        return None, None
    if to_minutes(start) >= to_minutes(end):
        raise HTTPException(422, "The 'until' time must be later than the 'from' time.")
    return start, end

class ProductIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    category: str
    condition: str | None = None
    hall_location: str | None = None
    image_urls: list[str] = Field(min_length=1, max_length=5)
    stock: int | None = Field(default=None, ge=0, le=100000)
    colors: list[str] = Field(default_factory=list, max_length=12)
    sizes: list[str] = Field(default_factory=list, max_length=12)
    available_from: str | None = None
    available_until: str | None = None
    whatsapp_number: str | None = Field(default=None, max_length=32, pattern=r"^\+?[0-9][0-9 ()-]{5,30}$")

    @field_validator("available_from", "available_until", mode="before")
    @classmethod
    def _t(cls, v):
        return clean_time(v)


class RestockIn(BaseModel):
    add: int | None = Field(default=None, ge=1, le=100000)
    stock: int | None = Field(default=None, ge=0, le=100000)


class ProductPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)
    category: str | None = None
    condition: str | None = None
    hall_location: str | None = None
    image_urls: list[str] | None = Field(default=None, min_length=1, max_length=5)
    stock: int | None = Field(default=None, ge=0, le=100000)
    colors: list[str] | None = Field(default=None, max_length=12)
    sizes: list[str] | None = Field(default=None, max_length=12)
    available_from: str | None = None
    available_until: str | None = None

    @field_validator("available_from", "available_until", mode="before")
    @classmethod
    def _t(cls, v):
        return clean_time(v)

class ProductStatusIn(BaseModel):
    status: str = Field(pattern="^(active|reserved|sold)$")

async def images_for(db: AsyncSession, ids: list) -> dict:
    out: dict = {}
    if ids:
        q = select(ProductImage.product_id, ProductImage.image_url).where(ProductImage.product_id.in_(ids)).order_by(ProductImage.id)
        for pid, url in (await db.execute(q)).all():
            out.setdefault(pid, []).append(url)
    return out

def card(p: Product, u: User, imgs: list[str]) -> dict:
    return {"id": str(p.id), "title": p.title, "price": float(p.price), "category": p.category, "condition": p.condition,
            "hall_location": p.hall_location, "stock": p.stock, "colors": p.colors or [], "sizes": p.sizes or [], "available_from": p.available_from, "available_until": p.available_until, "image": imgs[0] if imgs else None, "is_promoted": bool(p.is_promoted),
            "is_food": p.category == FOOD_CATEGORY,
            "seller": {
                "id": str(u.id), "name": u.store_name or u.full_name, "user_type": u.user_type,
                "pickup_location": u.hostel_or_business_address or p.hall_location,
                "pays_in_app": escrow_enabled() and bool(u.momo_recipient_code),
                "ordering": ordering_status(u, p),
            }}

@router.get("/meta")
async def meta():
    return {"categories": CATEGORIES, "conditions": CONDITIONS, "locations": LOCATIONS, "fees": {t: {**v, "promotion": promotion_fee_pesewas() / 100} for t, v in FEES.items()}, "delivery_fee": DELIVERY_FEE, "courier_enabled": courier_enabled(), "escrow_enabled": escrow_enabled()}

@router.get("/mine")
async def my_listings(user: User = Depends(get_verified_user), db: AsyncSession = Depends(get_db)):
    """The seller's own physical listings with stock, for the dashboard's quick restock list."""
    rows = (await db.execute(select(Product).where(Product.seller_id == user.id, Product.category != "Services")
                             .order_by(Product.created_at.desc()).limit(100))).scalars().all()
    imgs = await images_for(db, [p.id for p in rows])
    return [{"id": str(p.id), "title": p.title, "price": float(p.price), "stock": p.stock, "status": p.status,
             "image": (imgs.get(p.id) or [None])[0]} for p in rows]

@router.get("")
async def browse(q: str | None = None, category: str | None = None, condition: str | None = None,
                 location: str | None = None, min_price: Decimal | None = None, max_price: Decimal | None = None,
                 sellers: str = "all", db: AsyncSession = Depends(get_db)):
    stmt = select(Product, User).join(User, User.id == Product.seller_id).where(
        Product.status == "active",
        User.is_banned.is_(False),
        User.store_suspended_at.is_(None),
    )
    if q: stmt = stmt.where(Product.title.ilike(f"%{q}%"))
    if category: stmt = stmt.where(Product.category == category)
    if condition: stmt = stmt.where(Product.condition == condition)
    if location == OFF_CAMPUS:
        stmt = stmt.where(Product.hall_location.is_not(None), Product.hall_location.not_in(CAMPUS_PLACES))
    elif location:
        stmt = stmt.where(Product.hall_location == location)
    if min_price is not None: stmt = stmt.where(Product.price >= min_price)
    if max_price is not None: stmt = stmt.where(Product.price <= max_price)
    if sellers == "student": stmt = stmt.where(User.user_type == "student")
    clock = datetime.now(timezone.utc).strftime("%H:%M")  # Ghana is GMT, so UTC is local time
    stmt = stmt.where(or_(Product.available_from.is_(None), and_(Product.available_from <= clock, Product.available_until > clock)))
    rows = (await db.execute(stmt.order_by(Product.is_promoted.desc(), Product.created_at.desc()).limit(60))).all()
    imgs = await images_for(db, [p.id for p, _ in rows])
    return [card(p, u, imgs.get(p.id, [])) for p, u in rows]

@router.get("/{product_id}")
async def detail(product_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    row = (await db.execute(select(Product, User).join(User, User.id == Product.seller_id).where(Product.id == product_id))).first()
    if not row or row[1].is_banned or row[1].store_suspended_at is not None:
        raise HTTPException(404, "Listing not found.")
    p, u = row
    imgs = (await images_for(db, [p.id])).get(p.id, [])
    return {
        **card(p, u, imgs),
        "description": p.description,
        "images": imgs,
        "colors": p.colors or [],
        "sizes": p.sizes or [],
        "status": p.status,
        "seller": {
            "id": str(u.id), "name": u.store_name or u.full_name, "user_type": u.user_type,
            "pickup_location": u.hostel_or_business_address or p.hall_location,
            "pays_in_app": escrow_enabled() and bool(u.momo_recipient_code),
            "ordering": ordering_status(u, p),
            "phone_number": u.phone_number, "whatsapp_number": u.whatsapp_number,
        },
    }

@router.post("", status_code=201)
async def create(data: ProductIn, user: User = Depends(get_verified_user), db: AsyncSession = Depends(get_db)):
    if user.store_suspended_at is not None:
        raise HTTPException(403, "This business is currently suspended.")
    if data.category not in CATEGORIES:
        raise HTTPException(422, "Choose a listed category.")
    is_service = data.category == "Services"
    location = clean_location(data.hall_location)
    if not is_service and (data.condition not in CONDITIONS or not location):
        raise HTTPException(422, "Items need a listed condition and a location.")
    if not is_service and (data.stock is None or data.stock < 1):
        raise HTTPException(422, "Enter how many units you have in stock.")
    if not all(is_uploaded_image_url(url) for url in data.image_urls):
        raise HTTPException(422, "Upload images through the app first.")
    
    p = Product(
        seller_id=user.id, 
        title=data.title.strip(), 
        description=data.description, 
        price=data.price,
        category=data.category,
        condition=None if is_service else data.condition,
        hall_location=None if is_service else location,
        stock=None if is_service else data.stock,
        colors=[] if is_service else clean_options(data.colors),
        sizes=[] if is_service else clean_options(data.sizes),
        **dict(zip(("available_from", "available_until"), meal_window(data.available_from, data.available_until, data.category))),
    )
    if data.whatsapp_number:
        user.whatsapp_number = data.whatsapp_number.strip()
    db.add(p)
    await db.flush()
    db.add_all(ProductImage(product_id=p.id, image_url=u) for u in data.image_urls)
    await db.commit()
    return {"id": str(p.id)}


async def owned_product(product_id: uuid.UUID, user: User, db: AsyncSession) -> Product:
    product = await db.get(Product, product_id)
    if product is None:
        raise HTTPException(404, "Listing not found.")
    if product.seller_id != user.id:
        raise HTTPException(403, "You can only manage your own listings.")
    return product

@router.post("/{product_id}/restock")
async def restock(product_id: uuid.UUID, data: RestockIn, user: User = Depends(get_verified_user), db: AsyncSession = Depends(get_db)):
    """Quick stock change: add some units, or set the exact number. Reopens or closes the listing to match."""
    if (data.add is None) == (data.stock is None):
        raise HTTPException(422, "Send either how many to add, or the new stock number.")
    product = await owned_product(product_id, user, db)
    await db.refresh(product, with_for_update=True)
    if product.stock is None:
        raise HTTPException(409, "Services don't have stock.")
    product.stock = product.stock + data.add if data.add is not None else data.stock
    await sync_after_stock_edit(db, product)
    await db.commit()
    return {"stock": product.stock, "status": product.status}

@router.patch("/{product_id}")
async def edit_listing(
    product_id: uuid.UUID,
    data: ProductPatch,
    user: User = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
):
    product = await owned_product(product_id, user, db)
    await db.refresh(product, with_for_update=True)
    old_stock = product.stock
    changes = data.model_dump(exclude_unset=True)
    for key in ("title", "price", "category"):
        if key in changes and changes[key] is None:
            raise HTTPException(422, f"{key} cannot be empty.")
    if "category" in changes and changes["category"] not in CATEGORIES:
        raise HTTPException(422, "Choose a listed category.")
    if "condition" in changes and changes["condition"] is not None and changes["condition"] not in CONDITIONS:
        raise HTTPException(422, "Choose a listed condition.")
    if "hall_location" in changes and changes["hall_location"] is not None:
        changes["hall_location"] = clean_location(changes["hall_location"])
    category = changes.get("category", product.category)
    if category not in CATEGORIES:
        raise HTTPException(422, "Choose a listed category.")
    if category == "Services":
        changes["condition"] = None
        changes["hall_location"] = None
        changes["stock"] = None
        changes["colors"] = []
        changes["sizes"] = []
    else:
        stock = changes["stock"] if "stock" in changes else product.stock
        if stock is None:
            raise HTTPException(422, "Items need a stock quantity.")
        changes["stock"] = stock
        condition = changes.get("condition", product.condition)
        location = changes.get("hall_location", product.hall_location)
        if condition not in CONDITIONS or not location:
            raise HTTPException(422, "Items need a listed condition and location.")
    for key in ("colors", "sizes"):
        if key in changes:
            changes[key] = clean_options(changes[key])
    if {"available_from", "available_until", "category"} & changes.keys():
        changes["available_from"], changes["available_until"] = meal_window(
            changes.get("available_from", product.available_from), changes.get("available_until", product.available_until),
            changes.get("category", product.category))
    image_urls = changes.pop("image_urls", None)
    if image_urls is not None:
        if not all(is_uploaded_image_url(url) for url in image_urls):
            raise HTTPException(422, "Upload images through the app first.")
        await db.execute(delete(ProductImage).where(ProductImage.product_id == product.id))
        db.add_all(ProductImage(product_id=product.id, image_url=url) for url in image_urls)
    for key, value in changes.items():
        setattr(product, key, value.strip() if key == "title" and value else value)
    if product.stock != old_stock:
        await sync_after_stock_edit(db, product)
    await db.commit()
    return {"id": str(product.id)}


@router.patch("/{product_id}/status")
async def set_listing_status(
    product_id: uuid.UUID,
    data: ProductStatusIn,
    user: User = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
):
    product = (await db.execute(
        select(Product).where(Product.id == product_id).with_for_update()
    )).scalar_one_or_none()  # <-- Added .scalar_one_or_none() and closed the parenthesis properly
    
    if product is None:
        raise HTTPException(404, "Listing not found.")
    if product.seller_id != user.id:
        raise HTTPException(403, "You can only manage your own listings.")
    active_order = await db.scalar(
        select(Delivery.id)
        .where(
            Delivery.product_id == product.id,
            Delivery.status.in_(("awaiting_seller", "awaiting_payment", "pending", "ready_for_pickup", "accepted", "in_transit")),
        )
        .limit(1)
    )
    if active_order and data.status != "reserved":
        raise HTTPException(409, "This listing has an active order and cannot be reopened or marked sold.")
    if data.status == "active" and product.stock is not None and product.stock < 1:
        raise HTTPException(409, "Add stock before reopening this listing.")
    product.status = data.status
    await db.commit()
    return {"status": product.status}


@router.post("/{product_id}/promote")
async def promote_listing(
    product_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
):
    """One-time fee that floats the listing to the top of the marketplace."""
    product = await owned_product(product_id, user, db)
    if product.is_promoted:
        return {"status": "promoted"}
    if product.status != "active":
        raise HTTPException(409, "Only an active listing can be promoted.")
    amount = promotion_fee_pesewas()
    if amount <= 0:
        product.is_promoted = True
        await db.commit()
        return {"status": "promoted"}
    frontend_url = os.environ.get("FRONTEND_URL")
    if not frontend_url:
        raise HTTPException(503, "Payments are not available right now.")
    reference = new_reference()
    checkout = await paystack_initialize(
        email=user.email, amount=amount, reference=reference,
        callback_url=f"{frontend_url.rstrip('/')}/store/activated?reference={reference}&purpose=promotion",
        metadata={"user_id": str(user.id), "purpose": PURPOSE_PROMOTION, "product_id": str(product.id)},
    )
    db.add(Payment(user_id=user.id, purpose=PURPOSE_PROMOTION, product_id=product.id, reference=reference,
                   amount_pesewas=amount, currency=CURRENCY, status="pending"))
    await db.commit()
    return {"status": "payment_required", "authorization_url": checkout["authorization_url"],
            "reference": reference, "amount": amount / 100, "currency": CURRENCY}


@router.delete("/{product_id}")
async def delete_listing(
    product_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    db: AsyncSession = Depends(get_db),
):
    """Listings with delivery, chat or review history stay for the record: mark them sold instead."""
    product = await owned_product(product_id, user, db)
    has_delivery = await db.scalar(select(Delivery.id).where(Delivery.product_id == product.id).limit(1))
    has_chat = await db.scalar(select(ChatMessage.id).where(ChatMessage.product_id == product.id).limit(1))
    has_review = await db.scalar(
        select(Review.id).join(Delivery, Delivery.id == Review.delivery_id)
        .where(Delivery.product_id == product.id).limit(1)
    )
    if has_delivery or has_chat or has_review:
        raise HTTPException(409, "This listing has delivery, chat or review history, so it can't be deleted. Mark it sold instead.")
    await db.delete(product)
    await db.commit()
    return {"deleted": True}
