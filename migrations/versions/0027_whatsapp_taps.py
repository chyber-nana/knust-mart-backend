"""count WhatsApp taps on listings"""
from alembic import op
import sqlalchemy as sa

revision = "0027_whatsapp_taps"
down_revision = "0026_phone_signup"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("products", sa.Column("whatsapp_taps", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("products", "whatsapp_taps")
