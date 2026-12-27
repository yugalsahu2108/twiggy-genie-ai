from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.confirmation.models import OrderConfirmation


def ensure_unexpired(confirmation: OrderConfirmation) -> None:
    """Time can pass while waiting for a cart or confirmation row lock."""
    expires_at = confirmation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise HTTPException(400, "Confirmation expired. Preview the cart again.")


async def get_active_confirmation(
    db: AsyncSession,
    confirmation_id: UUID,
    user_id: UUID,
) -> OrderConfirmation | None:
    result = await db.execute(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.used_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
            OrderConfirmation.expires_at > datetime.now(timezone.utc),
        ).with_for_update().execution_options(populate_existing=True)
    )

    return result.scalar_one_or_none()


async def create_confirmation(
    db: AsyncSession,
    *,
    user_id: UUID,
    cart_id: UUID,
    cart_version: int,
    total_amount: int,
    preview_snapshot: dict,
) -> OrderConfirmation:
    confirmation = OrderConfirmation(
        user_id=user_id,
        cart_id=cart_id,
        cart_version=cart_version,
        total_amount=total_amount,
        preview_snapshot=preview_snapshot,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )

    db.add(confirmation)
    await db.flush()
    await db.refresh(confirmation)

    return confirmation
