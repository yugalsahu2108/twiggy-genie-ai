import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.orders.models import Order, OrderEvent


logger = logging.getLogger(__name__)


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
    *,
    commit: bool = True,
) -> Order:
    """Advance one locked order by one valid lifecycle state."""
    if order.status not in ORDER_STATUS_FLOW:
        return order

    current_index = ORDER_STATUS_FLOW.index(order.status)
    if current_index == len(ORDER_STATUS_FLOW) - 1:
        return order

    next_status = ORDER_STATUS_FLOW[current_index + 1]
    order.status = next_status
    order.updated_at = datetime.now(timezone.utc)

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
        order.delivered_at = order.updated_at

    if commit:
        await db.commit()
    return order


async def advance_due_orders(db: AsyncSession, step_seconds: int) -> int:
    """Workers share the queue. Cancellation and manual advances lock the same rows."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=step_seconds)
    due = (await db.scalars(
        select(Order).where(
            Order.status.in_(ORDER_STATUS_FLOW[:-1]), Order.updated_at <= cutoff,
        ).order_by(Order.updated_at, Order.id).limit(50).with_for_update(skip_locked=True)
    )).all()
    for order in due:
        await advance_order_status(db, order, commit=False)
    await db.commit()
    return len(due)


async def advance_order_to_elapsed(
    db: AsyncSession,
    order: Order,
    step_seconds: int,
) -> Order:
    """Catch an order up from its placement time without a background worker.

    This is used by serverless deployments where a process cannot stay alive
    between requests. A zero step disables the worker but keeps the demo clock
    at 15 seconds per lifecycle transition when the order is tracked, so a
    complete demo order finishes in about one minute.
    """
    if order.status not in ORDER_STATUS_FLOW or not order.placed_at:
        return order

    interval = step_seconds if step_seconds > 0 else 15
    placed_at = order.placed_at
    if placed_at.tzinfo is None:
        placed_at = placed_at.replace(tzinfo=timezone.utc)
    elapsed_seconds = max(
        0,
        (datetime.now(timezone.utc) - placed_at).total_seconds(),
    )
    target_index = min(
        len(ORDER_STATUS_FLOW) - 1,
        int(elapsed_seconds // interval),
    )
    current_index = ORDER_STATUS_FLOW.index(order.status)
    if target_index <= current_index:
        return order

    while current_index < target_index:
        await advance_order_status(db, order, commit=False)
        current_index += 1
    await db.commit()
    return order


async def run_simulator(session_factory, step_seconds: int) -> None:
    """Resume outstanding orders after restarts without scheduling a task per order."""
    while True:
        try:
            async with session_factory() as db:
                await advance_due_orders(db, step_seconds)
        except Exception:
            logger.exception("Order simulation tick failed, retrying on the next tick")
        await asyncio.sleep(min(5, step_seconds))
