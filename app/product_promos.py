"""Low-frequency automated product spotlights for KNUST Mart."""
import asyncio
import logging
import os
import random
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import or_, select

from .db import Session
from .models import Notification, Product, ProductPromoLog, User

log = logging.getLogger("knustmart.product_promos")
COOLDOWN_DAYS = max(14, int(os.getenv("PRODUCT_PROMO_COOLDOWN_DAYS", "14")))
INTERVAL_HOURS = 24


async def _ai_copy(product: Product) -> str:
    name = product.title.strip()
    source = (product.description or "").strip()
    category = (product.category or "").strip()
    api_key = os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY")
    if api_key:
        base = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.getenv("AI_MODEL", "gpt-4o-mini")
        prompt = (
            "Write one friendly, catchy product spotlight notification for a campus marketplace. "
            "Use only facts in the product details; do not invent discounts, availability, delivery, "
            "quality claims, or features. Keep it under 180 characters and invite the reader to view it. "
            "Return only the notification body.\n"
            f"Product name: {name}\nCategory: {category}\nSeller description: {source[:1200]}"
        )
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt}],
                          "temperature": 0.7, "max_tokens": 90},
                )
                response.raise_for_status()
                result = response.json()["choices"][0]["message"]["content"].strip()
                if result:
                    return result[:240]
        except Exception:
            log.exception("AI product-copy generation failed; using a factual fallback")

    # Keep the fallback factual when no AI service is configured.
    detail = source.rstrip(".! ")
    if detail:
        return f"Have a look at {name}: {detail[:145]}. View it on KNUST Mart."
    return f"Discover {name} on KNUST Mart. Tap to see the product details."


async def send_product_spotlight() -> int:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=COOLDOWN_DAYS)
    async with Session() as db:
        products = (await db.scalars(
            select(Product).where(Product.status == "active").order_by(Product.created_at.desc()).limit(100)
        )).all()
        if not products:
            return 0
        product = random.choice(products)
        recipients = (await db.scalars(
            select(User)
            .outerjoin(ProductPromoLog, ProductPromoLog.user_id == User.id)
            .where(
                User.is_email_verified.is_(True),
                or_(User.user_type != "student", User.is_verified_student.is_(True)),
                User.is_banned.is_(False),
                User.receive_product_promotions.is_(True),
                User.anonymized_at.is_(None),
                or_(ProductPromoLog.sent_at.is_(None), ProductPromoLog.sent_at < cutoff),
            )
        )).all()
        if not recipients:
            return 0
        body = await _ai_copy(product)
        link = f"/products/{product.id}"
        for recipient in recipients:
            db.add(Notification(
                user_id=recipient.id,
                notification_type="product_spotlight",
                title=f"Product spotlight: {product.title[:70]}",
                body=body,
                link=link,
            ))
            log_row = await db.get(ProductPromoLog, recipient.id)
            if log_row is None:
                db.add(ProductPromoLog(user_id=recipient.id, sent_at=now))
            else:
                log_row.sent_at = now
        await db.commit()
        log.info("Sent product spotlight for %s to %s users", product.id, len(recipients))
        return len(recipients)


async def product_promo_loop() -> None:
    """Run at most once a day; per-user cooldown prevents repetitive marketing."""
    while True:
        try:
            await asyncio.sleep(INTERVAL_HOURS * 60 * 60)
            await send_product_spotlight()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Product spotlight run failed")
            await asyncio.sleep(60 * 10)
