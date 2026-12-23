from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Order(Base):
    """Represents a confirmed food delivery order."""

    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    restaurant_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    confirmation_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "order_confirmations.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        unique=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="PLACED",
        index=True,
    )

    total_amount: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    delivery_city: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    delivery_address: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    eta_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    cancellation_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        lazy="raise",
    )


    events: Mapped[list["OrderEvent"]] = relationship(
        back_populates="order",
        order_by="OrderEvent.sequence_number",
        lazy="raise",
    )

    __table_args__ = (
        CheckConstraint(
            """
            status IN (
                'PLACED',
                'ACCEPTED',
                'PREPARING',
                'OUT_FOR_DELIVERY',
                'DELIVERED',
                'CANCELLED'
            )
            """,
            name="ck_orders_status",
        ),
        CheckConstraint(
            "total_amount > 0",
            name="ck_orders_total_amount",
        ),
        CheckConstraint(
            "eta_minutes > 0",
            name="ck_orders_eta_minutes",
        ),
    )


class OrderItem(Base):
    """Stores a snapshot of a purchased dish."""

    __tablename__ = "order_items"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"),
        nullable=False,
    )

    dish_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
    )

    dish_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    unit_price: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    order: Mapped["Order"] = relationship(
        back_populates="items",
        lazy="raise",
    )

    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "dish_id",
            name="uq_order_items_order_dish",
        ),
        CheckConstraint(
            "unit_price > 0",
            name="ck_order_items_unit_price",
        ),
        CheckConstraint(
            "quantity > 0",
            name="ck_order_items_quantity",
        ),
    )


class OrderEvent(Base):
    """Stores the status transition history of an order."""

    __tablename__ = "order_events"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"),
        nullable=False,
    )

    sequence_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order: Mapped["Order"] = relationship(
        back_populates="events",
        lazy="raise",
    )

    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "sequence_number",
            name="uq_order_events_sequence",
        ),
        UniqueConstraint(
            "order_id",
            "status",
            name="uq_order_events_status",
        ),
        CheckConstraint(
            "sequence_number > 0",
            name="ck_order_events_sequence",
        ),
        CheckConstraint(
            """
            status IN (
                'PLACED',
                'ACCEPTED',
                'PREPARING',
                'OUT_FOR_DELIVERY',
                'DELIVERED',
                'CANCELLED'
            )
            """,
            name="ck_order_events_status",
        ),
    )