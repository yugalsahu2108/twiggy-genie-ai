"""Isolate challenge accounts and retain explicit order limits on the cart."""
import sqlalchemy as sa
from alembic import op

revision = "9c51f132a7bc"
down_revision = "da408cd5f671"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evaluation_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("ALTER TABLE evaluation_sessions ENABLE ROW LEVEL SECURITY")
    op.add_column("carts", sa.Column("max_total", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_cart_max_total", "carts", "max_total > 0")


def downgrade():
    op.drop_constraint("ck_cart_max_total", "carts", type_="check")
    op.drop_column("carts", "max_total")
    op.drop_table("evaluation_sessions")
