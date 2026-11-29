"""Move runtime schema patches into a single serialized Alembic migration.

This migration is intentionally idempotent for databases where older application
startup hooks may already have created some of these objects.
"""
from alembic import op

revision = "0023_consolidate_schema"
down_revision = "0022_admin_moderation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # User/store/payout preferences and promotion opt-out.
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS receive_product_promotions boolean NOT NULL DEFAULT true")
    for name in ("momo_network", "momo_number", "momo_name", "momo_recipient_code",
                 "shop_open_time", "shop_close_time", "shop_paused_on"):
        op.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {name} text")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS username varchar(20)")

    # Product inventory and availability.
    op.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS stock integer")
    op.execute("""
        UPDATE products p SET stock = CASE
            WHEN p.category = 'Services' THEN NULL
            WHEN p.status = 'active' THEN 1
            WHEN p.status = 'reserved' AND NOT EXISTS (
                SELECT 1 FROM deliveries d WHERE d.product_id = p.id
                AND d.status IN ('awaiting_seller','pending','ready_for_pickup','accepted','in_transit')
            ) THEN 1
            ELSE 0 END
        WHERE p.stock IS NULL
    """)
    op.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS available_from text")
    op.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS available_until text")
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'products_stock_check') THEN
                ALTER TABLE products ADD CONSTRAINT products_stock_check CHECK (stock IS NULL OR stock >= 0);
            END IF;
        END $$
    """)

    # Escrow and delivery-payment fields.
    for name, sql_type in (
        ("item_amount", "numeric(10,2)"), ("service_fee", "numeric(8,2)"),
        ("amount_paid_pesewas", "integer"), ("payment_reference", "text"),
        ("paid_at", "timestamptz"), ("refunded_at", "timestamptz"),
        ("seller_paid_at", "timestamptz"), ("seller_released_at", "timestamptz"),
        ("prep_minutes", "integer"), ("cancel_reason", "text"),
    ):
        op.execute(f"ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS {name} {sql_type}")
    op.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS product_id uuid REFERENCES products(id) ON DELETE SET NULL")
    op.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS delivery_id uuid REFERENCES deliveries(id) ON DELETE SET NULL")
    op.execute("ALTER TABLE courier_payouts ADD COLUMN IF NOT EXISTS transfer_reference text")

    # Direct messaging and friend connections. Tables are created before the
    # deliveries.hint_id foreign key that references direct_messages.
    op.execute("""
        CREATE TABLE IF NOT EXISTS friendships (
            id serial PRIMARY KEY,
            requester_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            addressee_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','blocked')),
            created_at timestamptz NOT NULL DEFAULT now(),
            responded_at timestamptz,
            CHECK (requester_id <> addressee_id)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS direct_messages (
            id bigserial PRIMARY KEY,
            sender_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            receiver_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind text NOT NULL DEFAULT 'text' CHECK (kind IN ('text','hint')),
            body text,
            product_id uuid REFERENCES products(id) ON DELETE CASCADE,
            hint_status text CHECK (hint_status IN ('pending','bought','declined')),
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz,
            read_at timestamptz,
            CHECK (sender_id <> receiver_id)
        )
    """)
    op.execute("ALTER TABLE deliveries ADD COLUMN IF NOT EXISTS hint_id bigint REFERENCES direct_messages(id) ON DELETE SET NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_dm_pair ON direct_messages (sender_id, receiver_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_dm_receiver_unread ON direct_messages (receiver_id, read_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_dm_expires ON direct_messages (expires_at) WHERE expires_at IS NOT NULL")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS friendships_pair_key ON friendships (least(requester_id::text, addressee_id::text), greatest(requester_id::text, addressee_id::text))")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_key ON users (lower(username)) WHERE username IS NOT NULL")

    # Keep the status constraint aligned with the current application model.
    op.execute("ALTER TABLE deliveries DROP CONSTRAINT IF EXISTS deliveries_status_check")
    op.execute("""
        ALTER TABLE deliveries ADD CONSTRAINT deliveries_status_check
        CHECK (status IN ('awaiting_seller','awaiting_payment','pending','ready_for_pickup',
                          'accepted','in_transit','delivered','failed','disputed','cancelled'))
    """)

    # Automated promotion cooldown tracking.
    op.execute("""
        CREATE TABLE IF NOT EXISTS product_promo_logs (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            sent_at timestamptz NOT NULL DEFAULT now()
        )
    """)

    # Data cleanup previously performed during application startup.
    op.execute("UPDATE products SET hall_location = 'Queens' WHERE hall_location = 'Queen Elizabeth II'")


def downgrade() -> None:
    # Deliberately retain these compatibility columns/tables on downgrade:
    # dropping them could destroy live marketplace and messaging data.
    pass
