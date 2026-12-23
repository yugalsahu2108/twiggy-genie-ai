from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.modules.restaurants.models import Restaurant


class Dish(Base):
    """Represents a menu item belonging to a restaurant."""

    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(
        String(10),
        primary_key=True,
    )

    restaurant_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    veg_type: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        index=True,
    )

    jain_friendly: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    spice_level: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)),
        nullable=False,
    )

    price: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )

    prep_minutes: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    rating: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    restaurant: Mapped[Restaurant] = relationship(
        lazy="raise",
    )

    __table_args__ = (
        CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')",
            name="ck_dishes_veg_type",
        ),
        CheckConstraint(
            "spice_level BETWEEN 0 AND 5",
            name="ck_dishes_spice_level",
        ),
        CheckConstraint(
            "price > 0",
            name="ck_dishes_price",
        ),
        CheckConstraint(
            "prep_minutes > 0",
            name="ck_dishes_prep_minutes",
        ),
        CheckConstraint(
            "rating BETWEEN 0 AND 5",
            name="ck_dishes_rating",
        ),
        CheckConstraint(
            "NOT jain_friendly OR veg_type = 'veg'",
            name="ck_dishes_jain_vegetarian",
        ),
    )