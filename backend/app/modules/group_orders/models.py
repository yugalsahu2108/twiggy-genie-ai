from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GroupOrder(Base):
    __tablename__ = "group_orders"

    invite_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    host_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(default=1)
    # Each participant owns a map of dish IDs to quantities. Never serialize user IDs.
    picks: Mapped[dict[str, dict[str, int]]] = mapped_column(JSONB, default=dict)
