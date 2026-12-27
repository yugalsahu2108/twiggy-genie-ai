import asyncio
import json
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.modules.orders.schemas import (
    CancelOrderRequest,
    OrderResponse,
    PlaceOrderRequest,
    TrackOrderResponse,
    OrderItemResponse,
)
from app.modules.orders.service import (
    cancel_user_order,
    place_user_order,
    track_user_order,
)
from app.modules.orders.repository import get_order_for_user, get_orders_for_user
from app.simulator.order_simulator import advance_order_status


router = APIRouter(
    prefix="/api/orders",
    tags=["Orders"],
)


def _sse(event: str, payload: object) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def track_response(order) -> TrackOrderResponse:
    return TrackOrderResponse(
        id=order.id, status=order.status, total_amount=order.total_amount,
        eta_minutes=order.eta_minutes, delivery_city=order.delivery_city,
        delivery_address=order.delivery_address, placed_at=order.placed_at,
        updated_at=order.updated_at, delivered_at=order.delivered_at,
        cancellation_reason=order.cancellation_reason, restaurant_id=order.restaurant_id,
        items=[OrderItemResponse(dish_name=item.dish_name, quantity=item.quantity,
            unit_price=item.unit_price, line_total=item.quantity * item.unit_price)
            for item in order.items],
    )


@router.get(
    "",
    response_model=list[TrackOrderResponse],
)
async def list_orders(
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> list[TrackOrderResponse]:
    orders = await get_orders_for_user(db=db, user_id=UUID(str(user.id)))
    return [track_response(order) for order in orders]


@router.post(
    "",
    response_model=OrderResponse,
)
async def place_order(
    payload: PlaceOrderRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    return await place_user_order(
        db=db,
        user_id=UUID(str(user.id)),
        payload=payload,
    )


@router.get(
    "/{order_id}",
    response_model=TrackOrderResponse,
)
async def track_order(
    order_id: UUID,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> TrackOrderResponse:
    return await track_user_order(
        db=db,
        user_id=UUID(str(user.id)),
        order_id=order_id,
    )


@router.get("/{order_id}/stream")
async def stream_order(
    order_id: UUID,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Push order changes to the client over SSE until the order is terminal."""
    user_id = user.id
    async def events() -> AsyncIterator[str]:
        previous: tuple[str, str | None, int] | None = None
        for _ in range(240):
            try:
                order = await track_user_order(db, user_id, order_id)
                # Release the pooled connection while the subscriber is idle.
                await db.rollback()
            except Exception:
                yield _sse("error", {"message": "Order tracking is unavailable right now."})
                return
            fingerprint = (order.status, order.updated_at.isoformat() if order.updated_at else None, order.eta_minutes)
            if fingerprint != previous:
                yield _sse("update", order.model_dump(mode="json"))
                previous = fingerprint
            if order.status in {"DELIVERED", "CANCELLED"}:
                return
            await asyncio.sleep(5)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/{order_id}/advance",
    response_model=TrackOrderResponse,
)
async def advance_order(
    order_id: UUID,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> TrackOrderResponse:
    """Advance a user's order by one simulator lifecycle state."""
    app_user_id = UUID(str(user.id))
    order = await get_order_for_user(
        db=db,
        order_id=order_id,
        user_id=app_user_id,
        lock=True,
    )

    if order is None:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )

    order = await advance_order_status(db, order)

    return track_response(order)


@router.post(
    "/{order_id}/cancel",
    response_model=TrackOrderResponse,
)
async def cancel_order(
    order_id: UUID,
    payload: CancelOrderRequest | None = None,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> TrackOrderResponse:
    return await cancel_user_order(
        db=db,
        user_id=UUID(str(user.id)),
        order_id=order_id,
        payload=payload or CancelOrderRequest(),
    )
