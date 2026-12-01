import os
from dotenv import load_dotenv

# 1. Load environment variables first!
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from . import realtime  # noqa: F401  registers live notification/message publishing
from .routers import push as push_router, admin_stats, analytics, admin_users, ads, appeals, auth, deliveries, messages, notifications, payments, products, reviews, stores, uploads, vendors, friends, dm, shop, phone_auth

# Add this right at the very bottom of your main.py file:
app = FastAPI(title="KNUST Mart API")

cors_origins = [
    origin.strip()
    for origin in os.environ.get("CORS_ORIGINS", "").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

@app.get("/")
async def root():
    return {"message": "Welcome to the KNUST Mart & Student Courier API", "status": "online"}

@app.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)
async def health():
    # No database call on purpose: keeps Render awake without waking Neon.
    return {"ok": True}

app.include_router(auth.router)
app.include_router(admin_users.router)
app.include_router(admin_stats.router)
app.include_router(analytics.router)
app.include_router(phone_auth.router)
app.include_router(phone_auth.admin_router)
app.include_router(push_router.router)
app.include_router(shop.router)
app.include_router(appeals.router)
app.include_router(messages.router)
app.include_router(notifications.router)
app.include_router(deliveries.router)
app.include_router(products.router)
app.include_router(reviews.router)
app.include_router(vendors.router)
app.include_router(uploads.router)
app.include_router(ads.router)
app.include_router(stores.router)
app.include_router(payments.router)
app.include_router(friends.router)
app.include_router(dm.router)

@app.on_event("startup")
async def _startup_tasks() -> None:
    # Database schema changes are managed exclusively by Alembic migrations.
    # Keeping DDL out of worker startup prevents competing instances from
    # taking conflicting PostgreSQL locks during deploy/restart.
    import asyncio
    from .escrow import food_sweeper, send_announcement, sweeper
    from .db import Session
    from .switches import escrow_enabled

    if escrow_enabled():
        try:
            async with Session() as s:
                await send_announcement(s)
        except Exception:
            import logging
            logging.getLogger("knustmart").exception("Escrow announcement skipped")

    asyncio.create_task(sweeper())
    asyncio.create_task(food_sweeper())

    from .product_promos import product_promo_loop
    asyncio.create_task(product_promo_loop())
