from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.orders.models import Order


async def get_order_for_user(
    db: AsyncSession,
    order_id: UUID,
    user_id: UUID,
    *,
    lock: bool = False,
) -> Order | None:
    statement = (
        select(Order)
        .execution_options(populate_existing=True)
        .options(selectinload(Order.events), selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
    )

    result = await db.execute(statement.with_for_update() if lock else statement)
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
