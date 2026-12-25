from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.modules.orders.schemas import (
    OrderResponse,
    PlaceOrderRequest,
    TrackOrderResponse,
)
from app.modules.orders.service import (
    place_user_order,
    track_user_order,
)


router = APIRouter(
    prefix="/api/orders",
    tags=["Orders"],
)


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