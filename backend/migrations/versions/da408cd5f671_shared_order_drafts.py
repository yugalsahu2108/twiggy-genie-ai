"""Add expiring shared order drafts."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "da408cd5f671"
down_revision = "b7f4a1c2d9e0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "group_orders",
        sa.Column("invite_hash", sa.String(64), primary_key=True),
        sa.Column("host_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("restaurant_id", sa.String(10), sa.ForeignKey("restaurants.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("picks", JSONB(), nullable=False),
    )
    op.execute("ALTER TABLE group_orders ENABLE ROW LEVEL SECURITY")


def downgrade():
    op.drop_table("group_orders")
