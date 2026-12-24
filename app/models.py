import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import BigInteger, CHAR, ForeignKey, String, Text, Numeric, DateTime, Boolean, func, CheckConstraint, UniqueConstraint, Index, SmallInteger, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("user_type IN ('student', 'external')", name="users_user_type_check"),
        CheckConstraint(
            "store_activation_type IN ('free_launch', 'paid', 'legacy')",
            name="users_store_activation_type_check",
        ),
        CheckConstraint("banner_position_y BETWEEN 0 AND 100", name="users_banner_position_y_check"),
        CheckConstraint("logo_position_x BETWEEN 0 AND 100", name="users_logo_position_x_check"),
        CheckConstraint("logo_position_y BETWEEN 0 AND 100", name="users_logo_position_y_check"),
        CheckConstraint("banner_position_x BETWEEN 0 AND 100", name="users_banner_position_x_check"),
        CheckConstraint(
            "restriction IS NULL OR restriction IN ('suspended', 'banned')",
            name="users_restriction_check",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    username: Mapped[str | None] = mapped_column(String(20), nullable=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    user_type: Mapped[str] = mapped_column(Text, default="external", nullable=False)
    is_verified_student: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)
    is_email_verified: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    otp_code: Mapped[str | None] = mapped_column(String(6), nullable=True)
    otp_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terms_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    signup_visitor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signup_source: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    signup_medium: Mapped[str | None] = mapped_column(String(80), nullable=True)
    signup_campaign: Mapped[str | None] = mapped_column(String(120), nullable=True)
    business_terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    business_terms_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_courier: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)
    is_banned: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)
    receive_product_promotions: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    restriction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_admin: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)
    hostel_or_business_address: Mapped[str | None] = mapped_column(Text)
    store_name: Mapped[str | None] = mapped_column(Text)
    store_bio: Mapped[str | None] = mapped_column(Text)
    phone_number: Mapped[str | None] = mapped_column(String(32))
    phone_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    whatsapp_number: Mapped[str | None] = mapped_column(String(32))
    logo_url: Mapped[str | None] = mapped_column(Text)
    logo_position_x: Mapped[int] = mapped_column(default=50, server_default="50", nullable=False)
    logo_position_y: Mapped[int] = mapped_column(default=50, server_default="50", nullable=False)
    banner_url: Mapped[str | None] = mapped_column(Text)
    banner_position_x: Mapped[int] = mapped_column(default=50, server_default="50", nullable=False)
    banner_position_y: Mapped[int] = mapped_column(default=50, server_default="50", nullable=False)
    store_activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    store_activation_type: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    store_suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    momo_network: Mapped[str | None] = mapped_column(Text, nullable=True)
    momo_number: Mapped[str | None] = mapped_column(Text, nullable=True)
    momo_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    momo_recipient_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    shop_open_time: Mapped[str | None] = mapped_column(Text, nullable=True)
    shop_close_time: Mapped[str | None] = mapped_column(Text, nullable=True)
    shop_paused_on: Mapped[str | None] = mapped_column(Text, nullable=True)    
    courier_activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    courier_activation_type: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def store_live(self) -> bool:
        return self.store_activated_at is not None and self.store_suspended_at is None

class EmailVerification(Base):
    __tablename__ = "email_verifications"
    __table_args__ = (
        UniqueConstraint("verification_token", name="email_verifications_token_key"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    otp_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    verification_token: Mapped[str | None] = mapped_column(String(128), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)


class UserBadge(Base):
    __tablename__ = "user_badges"
    __table_args__ = (
        UniqueConstraint("user_id", "badge_key", name="user_badges_user_badge_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    badge_key: Mapped[str] = mapped_column(String(40), nullable=False)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class Friendship(Base):
    __tablename__ = "friendships"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    addressee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class DirectMessage(Base):
    __tablename__ = "direct_messages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    receiver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), default="text", server_default="text", nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    hint_status: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'sold', 'reserved')", name="products_status_check"),
        CheckConstraint("stock IS NULL OR stock >= 0", name="products_stock_check"),
        Index("products_status_category_location_idx", "status", "category", "hall_location"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    seller_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    hall_location: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, default="active", nullable=False)
    stock: Mapped[int | None] = mapped_column(nullable=True)  # None = not tracked (services)
    colors: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False)
    sizes: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False)
    available_from: Mapped[str | None] = mapped_column(Text, nullable=True)
    available_until: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_promoted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    whatsapp_taps: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class ProductImage(Base):
    __tablename__ = "product_images"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)

class CampusAd(Base):
    __tablename__ = "campus_ads"
    __table_args__ = (
        CheckConstraint(
            "duration IN ('day', 'week', 'month')",
            name="campus_ads_duration_check",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    alt_text: Mapped[str] = mapped_column(String(160), nullable=False)
    link_url: Mapped[str | None] = mapped_column(Text)
    duration: Mapped[str] = mapped_column(String(8), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_receiver_unread", "receiver_id", "read_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    receiver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_unread_created", "user_id", "read_at", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notification_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="reviews_rating_check"),
        UniqueConstraint("delivery_id", name="reviews_delivery_id_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deliveries.id"), nullable=False)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('awaiting_seller', 'awaiting_payment', 'pending', 'ready_for_pickup', 'accepted', 'in_transit', 'delivered', 'failed', 'disputed', 'cancelled')",
            name="deliveries_status_check",
        ),
        CheckConstraint(
            "fulfillment_type IN ('courier', 'pickup')",
            name="deliveries_fulfillment_type_check",
        ),
        Index(
            "deliveries_status_pickup_location_dropoff_location_idx",
            "status",
            "pickup_location",
            "dropoff_location",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    buyer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    courier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    fulfillment_type: Mapped[str] = mapped_column(Text, default="courier", server_default="'courier'", nullable=False)
    item_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    service_fee: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    amount_paid_pesewas: Mapped[int | None] = mapped_column(nullable=True)
    payment_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seller_paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seller_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dropoff_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    chosen_color: Mapped[str | None] = mapped_column(Text, nullable=True)
    chosen_size: Mapped[str | None] = mapped_column(Text, nullable=True)
    choose_courier: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    pickup_location: Mapped[str] = mapped_column(Text, nullable=False)
    dropoff_location: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    courier_available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seller_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    prep_minutes: Mapped[int | None] = mapped_column(nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_qr_token: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    pin_code: Mapped[str] = mapped_column(CHAR(6), nullable=False)
    status: Mapped[str] = mapped_column(Text, default="pending", server_default="'pending'", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hint_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("direct_messages.id", ondelete="SET NULL"), nullable=True)


class DeliveryOffer(Base):
    __tablename__ = "delivery_offers"
    __table_args__ = (
        CheckConstraint("price > 0", name="delivery_offers_price_check"),
        CheckConstraint("status IN ('open', 'chosen', 'rejected', 'withdrawn')", name="delivery_offers_status_check"),
        UniqueConstraint("delivery_id", "courier_id", name="delivery_offers_delivery_courier_key"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deliveries.id", ondelete="CASCADE"), index=True, nullable=False)
    courier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    status: Mapped[str] = mapped_column(Text, default="open", server_default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("endpoint", name="push_subscriptions_endpoint_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AuthRateLimit(Base):
    __tablename__ = "auth_rate_limits"
    __table_args__ = (
        UniqueConstraint("action", "subject", "window_start", name="auth_rate_limits_bucket_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(320), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, nullable=False)


class Appeal(Base):
    __tablename__ = "appeals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="appeals_status_check",
        ),
        Index(
            "appeals_one_pending_per_user_idx",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, default="pending", server_default="'pending'", nullable=False)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text)


class CourierPayout(Base):
    __tablename__ = "courier_payouts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'paid', 'failed')",
            name="courier_payouts_status_check",
        ),
        UniqueConstraint("delivery_id", name="courier_payouts_delivery_id_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    courier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deliveries.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    transfer_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, default="pending", server_default="'pending'", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_pesewas > 0", name="payments_amount_check"),
        CheckConstraint("status IN ('pending', 'success', 'flagged', 'failed')", name="payments_status_check"),
        UniqueConstraint("reference", name="payments_reference_key"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    delivery_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("deliveries.id", ondelete="SET NULL"), nullable=True)
    reference: Mapped[str] = mapped_column(Text, nullable=False)
    amount_pesewas: Mapped[int] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="GHS", server_default="GHS", nullable=False)
    status: Mapped[str] = mapped_column(Text, default="pending", server_default="pending", nullable=False)
    provider_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PasswordReset(Base):
    __tablename__ = "password_resets"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PhoneAuthCode(Base):
    __tablename__ = "phone_auth_codes"
    __table_args__ = (
        UniqueConstraint("phone_number", "purpose", name="phone_auth_codes_phone_purpose_key"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ProductPromoLog(Base):
    """Tracks the last automated product-promotion notification sent to each user."""
    __tablename__ = "product_promo_logs"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class SiteVisit(Base):
    """One anonymous page view. Visitors and sessions are random ids made by the browser."""
    __tablename__ = "site_visits"
    __table_args__ = (Index("ix_site_visits_visitor", "visitor_id"), Index("ix_site_visits_campaign", "source", "campaign"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(80), default="direct", server_default="direct", nullable=False)
    medium: Mapped[str] = mapped_column(String(80), default="none", server_default="none", nullable=False)
    campaign: Mapped[str | None] = mapped_column(String(120), nullable=True)
    referrer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True, nullable=False)
