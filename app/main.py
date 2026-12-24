import os
from dotenv import load_dotenv

# 1. Load environment variables first!
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from . import realtime  # noqa: F401  registers live notification/message publishing
from .routers import push as push_router, admin_stats, analytics, admin_users, ads, appeals, auth, messages, notifications, products, stores, uploads, vendors, friends, dm, phone_auth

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
app.include_router(appeals.router)
app.include_router(messages.router)
app.include_router(notifications.router)
app.include_router(products.router)
app.include_router(vendors.router)
app.include_router(uploads.router)
app.include_router(ads.router)
app.include_router(stores.router)
app.include_router(friends.router)
app.include_router(dm.router)

