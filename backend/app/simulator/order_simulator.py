from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.models import Order, OrderEvent


ORDER_STATUS_FLOW = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)


async def advance_order_status(
    db: AsyncSession,
    order: Order,
) -> Order:
    """Advance an order by one valid lifecycle state."""
    if order.status not in ORDER_STATUS_FLOW:
        return order

    current_index = ORDER_STATUS_FLOW.index(order.status)
    if current_index == len(ORDER_STATUS_FLOW) - 1:
        return order

    next_status = ORDER_STATUS_FLOW[current_index + 1]
    order.status = next_status

    latest_sequence_result = await db.execute(
        select(OrderEvent.sequence_number)
        .where(OrderEvent.order_id == order.id)
        .order_by(OrderEvent.sequence_number.desc())
        .limit(1)
    )
    latest_sequence = latest_sequence_result.scalar_one_or_none() or 0

    db.add(
        OrderEvent(
            order_id=order.id,
            sequence_number=latest_sequence + 1,
            status=next_status,
            message=f"Order status changed to {next_status}.",
        )
    )

    if next_status == "DELIVERED":
        order.delivered_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(order)
    return order
