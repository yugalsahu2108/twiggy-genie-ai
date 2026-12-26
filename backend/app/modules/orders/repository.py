from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.confirmation.models import OrderConfirmation
from app.modules.orders.models import Order


async def get_confirmation_for_user(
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
        ).with_for_update()
    )

    return result.scalar_one_or_none()


async def get_order_for_user(
    db: AsyncSession,
    order_id: UUID,
    user_id: UUID,
) -> Order | None:
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.events), selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
    )

    return result.scalar_one_or_none()


async def get_orders_for_user(
    db: AsyncSession,
    user_id: UUID,
    limit: int = 50,
) -> list[Order]:
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == user_id)
        .order_by(Order.placed_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())
