from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OrderConfirmation(Base):
    """Stores a temporary, single-use order confirmation."""

    __tablename__ = "order_confirmations"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    cart_id: Mapped[UUID] = mapped_column(
        ForeignKey("carts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    cart_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    total_amount: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    preview_snapshot: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text(
            "CURRENT_TIMESTAMP + INTERVAL '5 minutes'"
        ),
        nullable=False,
    )

    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    invalidated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    second_confirmation_id: Mapped[UUID | None] = mapped_column(
        unique=True,
        nullable=True,
    )

    second_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "total_amount > 0",
            name="ck_confirmations_total_amount",
        ),
        CheckConstraint(
            "cart_version >= 1",
            name="ck_confirmations_cart_version",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_confirmations_expiry",
        ),
        CheckConstraint(
            "used_at IS NULL OR invalidated_at IS NULL",
            name="ck_confirmations_used_or_invalidated",
        ),
        CheckConstraint(
            """
            second_confirmed_at IS NULL
            OR second_confirmation_id IS NOT NULL
            """,
            name="ck_confirmations_second_approval",
        ),
        CheckConstraint(
            """
            used_at IS NULL
            OR total_amount <= 2000
            OR second_confirmed_at IS NOT NULL
            """,
            name="ck_confirmations_high_value",
        ),
    )