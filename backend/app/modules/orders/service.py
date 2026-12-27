from sqlalchemy import func
from uuid import UUID


from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.guardrails.cart import cart_guardrail_violations
from app.guardrails.budget import enforce_total
from app.modules.cart.repository import get_cart, get_user_profile

from app.modules.orders.repository import get_order_for_user
from app.modules.orders.schemas import TrackOrderResponse
from app.modules.orders.schemas import CancelOrderRequest

from app.modules.orders.models import Order, OrderEvent, OrderItem
from app.modules.confirmation.repository import ensure_unexpired, get_active_confirmation
from app.modules.orders.schemas import (
    OrderResponse,
    PlaceOrderRequest,
)
from app.modules.restaurants.models import Restaurant
from app.utils.pricing import calculate_order_totals
from app.utils.eta import delivery_point, estimate_eta_minutes
from app.core.config import settings
from app.simulator.order_simulator import advance_order_to_elapsed


async def place_user_order(
    db: AsyncSession,
    user_id: UUID,
    payload: PlaceOrderRequest,
) -> OrderResponse:
    confirmation = await get_active_confirmation(
        db=db,
        confirmation_id=payload.confirmation_id,
        user_id=user_id,
    )

    if confirmation is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, expired, or already-used confirmation ID.",
        )

    if confirmation.total_amount > 2000 and (
        payload.second_confirmation_id is None
        or confirmation.second_confirmation_id != payload.second_confirmation_id
        or confirmation.second_confirmed_at is None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order requires a second confirmation.",
        )

    cart = await get_cart(db, user_id, lock=True)

    if cart is None or not cart.items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cart is empty.",
        )

    if cart.id != confirmation.cart_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirmation does not match the current cart.",
        )

    if cart.version != confirmation.cart_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cart changed after preview. Create a new preview.",
        )

    restaurant_result = await db.execute(
        select(Restaurant).execution_options(populate_existing=True).with_for_update(read=True).where(
            Restaurant.id == cart.restaurant_id
        )
    )
    restaurant = restaurant_result.scalar_one_or_none()

    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Restaurant not found.",
        )

    if not restaurant.is_open:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Restaurant is closed and cannot accept orders.",
        )

    profile = await get_user_profile(db, user_id)

    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )

    snapshot = confirmation.preview_snapshot
    if "delivery_city" in snapshot and (
        snapshot["delivery_city"] != profile.city or snapshot["delivery_address"] != profile.address
    ):
        raise HTTPException(409, "Delivery address changed. Please preview your cart again.")
    violations = cart_guardrail_violations(
        cart.items, profile, excluded=snapshot.get("excluded"), diet=snapshot.get("diet"),
    )
    if violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Cart no longer satisfies your saved preferences.", "violations": violations},
        )

    subtotal = sum(
        item.quantity * item.dish.price
        for item in cart.items
    )
    total_amount = calculate_order_totals(subtotal).total
    enforce_total(total_amount, cart.max_total)
    enforce_total(total_amount, confirmation.preview_snapshot.get("max_total"))
    if total_amount != confirmation.total_amount:
        raise HTTPException(409, "Prices changed. Review a new order preview.")

    prep_minutes = max(
        item.dish.prep_minutes
        for item in cart.items
    )
    if "travel_minutes" in snapshot and not snapshot.get("use_profile_location"):
        eta_minutes = prep_minutes + snapshot["travel_minutes"]
    else:
        # Recheck the saved pin, which can change independently of the address.
        lat, lng, _ = delivery_point(profile.city, profile.latitude, profile.longitude)
        eta_minutes = estimate_eta_minutes(prep_minutes, restaurant.lat, restaurant.lng, lat, lng)
        if "travel_minutes" in snapshot and eta_minutes - prep_minutes != snapshot["travel_minutes"]:
            raise HTTPException(409, "Delivery location changed. Please preview your cart again.")
    if snapshot.get("max_eta") is not None and eta_minutes > snapshot["max_eta"]:
        raise HTTPException(409, "Delivery time changed. Please preview your cart again.")

    ensure_unexpired(confirmation)
    order = Order(
        user_id=user_id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        status="PLACED",
        total_amount=total_amount,
        delivery_city=profile.city,
        delivery_address=profile.address,
        eta_minutes=eta_minutes,
    )
    db.add(order)
    await db.flush()

    for cart_item in cart.items:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=cart_item.dish_id,
                dish_name=cart_item.dish.name,
                unit_price=cart_item.dish.price,
                quantity=cart_item.quantity,
            )
        )

    cart.items.clear()
    cart.max_total = None
    cart.restaurant_id = None
    cart.version += 1

    db.add(
        OrderEvent(
            order_id=order.id,
            sequence_number=1,
            status="PLACED",
            message="Order placed successfully.",
        )
    )

    confirmation.used_at = func.now()

    await db.commit()
    await db.refresh(order)

    return OrderResponse(
        id=order.id,
        confirmation_id=order.confirmation_id,
        restaurant_id=order.restaurant_id,
        status=order.status,
        total_amount=order.total_amount,
        delivery_city=order.delivery_city,
        delivery_address=order.delivery_address,
        eta_minutes=order.eta_minutes,
        placed_at=order.placed_at,
    )




async def track_user_order(
    db: AsyncSession,
    user_id: UUID,
    order_id: UUID,
) -> TrackOrderResponse:
    order = await get_order_for_user(
        db=db,
        order_id=order_id,
        user_id=user_id,
        lock=True,
    )

    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )

    # Vercel/serverless deployments cannot keep the simulator loop alive.
    # Advance by elapsed time whenever the user checks the order instead.
    order = await advance_order_to_elapsed(
        db,
        order,
        settings.ORDER_SIMULATOR_STEP_SECONDS,
    )

    return TrackOrderResponse(
        id=order.id,
        status=order.status,
        total_amount=order.total_amount,
        eta_minutes=order.eta_minutes,
        delivery_city=order.delivery_city,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
        updated_at=order.updated_at,
        delivered_at=order.delivered_at,
        cancellation_reason=order.cancellation_reason,
        restaurant_id=order.restaurant_id,
        items=[
            {
                "dish_name": item.dish_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "line_total": item.quantity * item.unit_price,
            }
            for item in order.items
        ],
    )


async def cancel_user_order(
    db: AsyncSession,
    user_id: UUID,
    order_id: UUID,
    payload: CancelOrderRequest,
) -> TrackOrderResponse:
    order = await get_order_for_user(
        db=db,
        order_id=order_id,
        user_id=user_id,
        lock=True,
    )

    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )

    if order.status == "CANCELLED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Order is already cancelled.",
        )

    if order.status not in {"PLACED", "ACCEPTED", "PREPARING"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Order can no longer be cancelled.",
        )

    latest_sequence_result = await db.execute(
        select(OrderEvent.sequence_number)
        .where(OrderEvent.order_id == order.id)
        .order_by(OrderEvent.sequence_number.desc())
        .limit(1)
    )
    latest_sequence = latest_sequence_result.scalar_one_or_none() or 0

    order.status = "CANCELLED"
    order.cancellation_reason = payload.reason or "Cancelled by user."
    order.cancelled_at = func.now()

    db.add(
        OrderEvent(
            order_id=order.id,
            sequence_number=latest_sequence + 1,
            status="CANCELLED",
            message=order.cancellation_reason,
        )
    )

    await db.commit()
    await db.refresh(order)

    return TrackOrderResponse(
        id=order.id,
        status=order.status,
        total_amount=order.total_amount,
        eta_minutes=order.eta_minutes,
        delivery_city=order.delivery_city,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
        updated_at=order.updated_at,
        delivered_at=order.delivered_at,
        cancellation_reason=order.cancellation_reason,
    )
