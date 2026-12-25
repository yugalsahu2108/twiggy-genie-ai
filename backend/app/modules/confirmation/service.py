from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cart.repository import get_cart
from app.modules.confirmation.repository import create_confirmation
from app.modules.confirmation.schemas import (
    OrderPreviewItem,
    OrderPreviewResponse,
    SecondConfirmationResponse,
)
from app.modules.confirmation.repository import get_active_confirmation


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


async def confirm_high_value_order(
    db: AsyncSession,
    user_id: UUID,
    confirmation_id: UUID,
) -> SecondConfirmationResponse:
    confirmation = await get_active_confirmation(db, confirmation_id, user_id)

    if confirmation is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, expired, or already-used confirmation ID.",
        )

    if confirmation.total_amount <= 2000:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This order does not require a second confirmation.",
        )

    if confirmation.second_confirmation_id is None:
        confirmation.second_confirmation_id = uuid4()
        confirmation.second_confirmed_at = func.now()
        await db.commit()
        await db.refresh(confirmation)

    return SecondConfirmationResponse(
        confirmation_id=confirmation.id,
        second_confirmation_id=confirmation.second_confirmation_id,
        total_amount=confirmation.total_amount,
        expires_at=confirmation.expires_at,
    )
