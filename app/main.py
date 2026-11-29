import os
from dotenv import load_dotenv

# 1. Load environment variables first!
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from . import realtime  # noqa: F401  registers live notification/message publishing
from .routers import push as push_router, admin_stats, admin_users, ads, appeals, auth, deliveries, messages, notifications, payments, products, reviews, stores, uploads, vendors, friends, dm, shop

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
async def _ensure_schema() -> None:
    from .db import engine
    from .stock import ensure_stock_column
    await ensure_stock_column(engine)
    await _ensure_moderation_columns(engine)
    async with engine.begin() as conn:
        from sqlalchemy import text
        await conn.execute(text("alter table users add column if not exists receive_product_promotions boolean not null default true"))
    await _ensure_promotion_support(engine)
    await _ensure_escrow_support(engine)
    import asyncio
    from .escrow import food_sweeper, send_announcement, sweeper
    from .db import Session
    from .switches import escrow_enabled
    if escrow_enabled():
        async with Session() as s:
            await send_announcement(s)
    asyncio.create_task(sweeper())
    asyncio.create_task(food_sweeper())
    from sqlalchemy import text
    async with engine.begin() as conn:
        await conn.execute(text("""
            create table if not exists product_promo_logs (
                user_id uuid primary key references users(id) on delete cascade,
                sent_at timestamptz not null default now()
            )
        """))
    from .product_promos import product_promo_loop
    asyncio.create_task(product_promo_loop())

async def _ensure_promotion_support(engine) -> None:
    from sqlalchemy import text
    async with engine.begin() as conn:
        await conn.execute(text(
            "alter table payments add column if not exists product_id uuid references products(id) on delete set null"))
        await conn.execute(text(
            "update products set hall_location = 'Queens' where hall_location = 'Queen Elizabeth II'"))


async def _ensure_escrow_support(engine) -> None:
    from sqlalchemy import text
    stmts = [
        "alter table deliveries add column if not exists item_amount numeric(10,2)",
        "alter table deliveries add column if not exists service_fee numeric(8,2)",
        "alter table deliveries add column if not exists amount_paid_pesewas integer",
        "alter table deliveries add column if not exists payment_reference text",
        "alter table deliveries add column if not exists paid_at timestamptz",
        "alter table deliveries add column if not exists refunded_at timestamptz",
        "alter table deliveries add column if not exists seller_paid_at timestamptz",
        "alter table payments add column if not exists delivery_id uuid references deliveries(id) on delete set null",
        "alter table courier_payouts add column if not exists transfer_reference text",
        "alter table users add column if not exists momo_network text",
        "alter table users add column if not exists momo_number text",
        "alter table users add column if not exists momo_name text",
        "alter table users add column if not exists momo_recipient_code text",
        "alter table users add column if not exists username varchar(20)",
        """create table if not exists friendships (
            id serial primary key,
            requester_id uuid not null references users(id) on delete cascade,
            addressee_id uuid not null references users(id) on delete cascade,
            status text not null default 'pending' check (status in ('pending','accepted','blocked')),
            created_at timestamptz not null default now(),
            responded_at timestamptz,
            check (requester_id <> addressee_id))""",
        """create table if not exists direct_messages (
            id bigserial primary key,
            sender_id uuid not null references users(id) on delete cascade,
            receiver_id uuid not null references users(id) on delete cascade,
            kind text not null default 'text' check (kind in ('text','hint')),
            body text,
            product_id uuid references products(id) on delete cascade,
            hint_status text check (hint_status in ('pending','bought','declined')),
            created_at timestamptz not null default now(),
            expires_at timestamptz,
            read_at timestamptz,
            check (sender_id <> receiver_id))""",
        "create index if not exists ix_dm_pair on direct_messages (sender_id, receiver_id, created_at)",
        "create index if not exists ix_dm_receiver_unread on direct_messages (receiver_id, read_at)",
        "create index if not exists ix_dm_expires on direct_messages (expires_at) where expires_at is not null",
        "alter table deliveries add column if not exists hint_id bigint references direct_messages(id) on delete set null",
        "create unique index if not exists friendships_pair_key on friendships (least(requester_id::text, addressee_id::text), greatest(requester_id::text, addressee_id::text))",
        "create unique index if not exists users_username_lower_key on users (lower(username))",
        "alter table deliveries drop constraint if exists deliveries_status_check",
        "alter table deliveries add constraint deliveries_status_check check (status in ('awaiting_seller','awaiting_payment','pending','ready_for_pickup','accepted','in_transit','delivered','failed','disputed','cancelled'))",
                "alter table users add column if not exists shop_open_time text",
        "alter table users add column if not exists shop_close_time text",
        "alter table users add column if not exists shop_paused_on text",
                "alter table deliveries add column if not exists prep_minutes integer",
        "alter table deliveries add column if not exists cancel_reason text",
        "alter table products add column if not exists available_from text",
        "alter table products add column if not exists available_until text",
    ]
    async with engine.begin() as conn:
        for s in stmts:
            await conn.execute(text(s))


async def _ensure_moderation_columns(engine) -> None:
    from sqlalchemy import text
    async with engine.begin() as conn:
        restriction = await conn.scalar(text(
            "select 1 from information_schema.columns "
            "where table_schema = current_schema() and table_name = 'users' and column_name = 'restriction'"))
        if not restriction:
            await conn.execute(text("alter table users add column restriction varchar(16)"))
            await conn.execute(text(
                "update users set restriction = 'suspended' where is_banned is true and restriction is null"))
            await conn.execute(text(
                "alter table users add constraint users_restriction_check "
                "check (restriction is null or restriction in ('suspended', 'banned'))"))
        suspended = await conn.scalar(text(
            "select 1 from information_schema.columns "
            "where table_schema = current_schema() and table_name = 'users' and column_name = 'store_suspended_at'"))
        if not suspended:
            await conn.execute(text("alter table users add column store_suspended_at timestamptz"))
