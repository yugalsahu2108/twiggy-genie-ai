"""Short-lived bearer sessions for isolated challenge users."""
from datetime import datetime
from hashlib import sha256
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import DateTime, ForeignKey, String, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.users.models import User


class EvaluationSession(Base):
    __tablename__ = "evaluation_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


async def evaluation_user(db: AsyncSession, token: str) -> User:
    user = await db.scalar(
        select(User).join(EvaluationSession, EvaluationSession.user_id == User.id).where(
            EvaluationSession.token_hash == token_digest(token),
            EvaluationSession.expires_at > func.now(),
            User.user_type == "evaluation",
            User.is_active.is_(True),
        )
    )
    if user is None:
        raise HTTPException(401, "Invalid or expired evaluation token.", headers={"WWW-Authenticate": "Bearer"})
    return user
