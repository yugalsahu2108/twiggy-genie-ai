from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class User(Base):
    """Application identity for regular and evaluation users."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    supabase_user_id: Mapped[UUID | None] = mapped_column(
        unique=True,
        nullable=True,
    )

    user_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="regular",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    profile: Mapped["Profile"] = relationship(
        back_populates="user",
        uselist=False,
        lazy="raise",
    )

    __table_args__ = (
        CheckConstraint(
            "user_type IN ('regular', 'evaluation')",
            name="ck_users_user_type",
        ),
        CheckConstraint(
            """
            (user_type = 'regular' AND supabase_user_id IS NOT NULL)
            OR
            (user_type = 'evaluation' AND supabase_user_id IS NULL)
            """,
            name="ck_users_identity_type",
        ),
    )


class Profile(Base):
    """Stores delivery details and dietary preferences."""

    __tablename__ = "profiles"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )

    full_name: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    city: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    address: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    latitude: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    longitude: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    diet: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)),
        nullable=False,
        default=list,
    )

    budget: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=500,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(
        back_populates="profile",
        lazy="raise",
    )

    __table_args__ = (
        CheckConstraint(
            "diet IN ('any', 'veg', 'jain', 'eggetarian', 'nonveg')",
            name="ck_profiles_diet",
        ),
        CheckConstraint(
            "budget > 0",
            name="ck_profiles_budget",
        ),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90",
            name="ck_profiles_latitude",
        ),
        CheckConstraint(
            "longitude BETWEEN -180 AND 180",
            name="ck_profiles_longitude",
        ),
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)",
            name="ck_profiles_coordinates_pair",
        ),
    )
