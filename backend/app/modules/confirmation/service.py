from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cart.repository import get_cart
from app.modules.confirmation.repository import create_confirmation
from app.modules.confirmation.schemas import (
    OrderPreviewItem,
    OrderPreviewResponse,
)


async def preview_user_order(
    db: AsyncSession,
    user_id: UUID,
) -> OrderPreviewResponse:
    cart = await get_cart(db, user_id)

    if cart is None or not cart.items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cart is empty.",
        )

    if cart.restaurant_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cart has no restaurant.",
        )

    items = []
    total_amount = 0

    for item in cart.items:
        line_total = item.quantity * item.dish.price
        total_amount += line_total

        items.append(
            OrderPreviewItem(
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                quantity=item.quantity,
                unit_price=item.dish.price,
                line_total=line_total,
            )
        )

    snapshot = {
        "restaurant_id": cart.restaurant_id,
        "items": [
            item.model_dump()
            for item in items
        ],
        "total_amount": total_amount,
    }

    confirmation = await create_confirmation(
        db=db,
        user_id=user_id,
        cart_id=cart.id,
        cart_version=cart.version,
        total_amount=total_amount,
        preview_snapshot=snapshot,
    )

    await db.commit()

    return OrderPreviewResponse(
        confirmation_id=confirmation.id,
        cart_id=cart.id,
        restaurant_id=cart.restaurant_id,
        items=items,
        total_amount=total_amount,
        expires_at=confirmation.expires_at,
        requires_second_confirmation=total_amount > 2000,
    )