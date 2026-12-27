from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.guardrails.cart import cart_guardrail_violations
from app.guardrails.budget import check_cart_budget
from app.modules.cart.repository import get_cart, get_user_profile
from app.modules.confirmation.repository import create_confirmation, ensure_unexpired, get_active_confirmation
from app.modules.confirmation.schemas import (
    OrderPreviewItem,
    OrderPreviewResponse,
    SecondConfirmationResponse,
)
from app.utils.pricing import calculate_order_totals
from app.utils.eta import delivery_point, estimate_eta_minutes
from app.modules.restaurants.models import Restaurant


async def preview_user_order(
    db: AsyncSession,
    user_id: UUID,
    *,
    max_total: int | None = None,
    excluded: list[str] | None = None,
    diet: str | None = None,
    max_eta: int | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> OrderPreviewResponse:
    cart = await get_cart(db, user_id, lock=True)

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

    profile = await get_user_profile(db, user_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User profile not found.")
    violations = cart_guardrail_violations(cart.items, profile, excluded=excluded, diet=diet)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": f"{violations[0]}. Please update your cart.", "violations": violations},
        )

    check_cart_budget(cart, max_total)
    restaurant = await db.get(Restaurant, cart.restaurant_id, populate_existing=True)
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "Restaurant is closed and cannot accept orders.")
    if (latitude is None) != (longitude is None):
        raise HTTPException(400, "Provide latitude and longitude together.")
    use_profile_location = latitude is None
    if use_profile_location:
        latitude, longitude = profile.latitude, profile.longitude
    lat, lng, basis = delivery_point(profile.city, latitude, longitude)
    prep = max(item.dish.prep_minutes for item in cart.items)
    eta = estimate_eta_minutes(prep, restaurant.lat, restaurant.lng, lat, lng)
    if max_eta is not None and (basis == "prep_only" or eta > max_eta):
        raise HTTPException(409, f"I can’t confirm delivery within {max_eta} minutes for this cart. Please review your location or time limit.")
    items = []
    subtotal = 0

    for item in cart.items:
        line_total = item.quantity * item.dish.price
        subtotal += line_total

        items.append(
            OrderPreviewItem(
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                quantity=item.quantity,
                unit_price=item.dish.price,
                line_total=line_total,
            )
        )

    totals = calculate_order_totals(subtotal)
    snapshot = {
        "excluded": excluded or [],
        "diet": diet,
        "max_eta": max_eta,
        "travel_minutes": eta - prep,
        "use_profile_location": use_profile_location,
        "delivery_city": profile.city,
        "delivery_address": profile.address,
        "max_total": cart.max_total,
        "restaurant_id": cart.restaurant_id,
        "items": [
            item.model_dump()
            for item in items
        ],
        "total_amount": totals.total,
        "subtotal": totals.subtotal,
        "tax_amount": totals.tax_amount,
        "delivery_fee": totals.delivery_fee,
    }

    confirmation = await create_confirmation(
        db=db,
        user_id=user_id,
        cart_id=cart.id,
        cart_version=cart.version,
        total_amount=totals.total,
        preview_snapshot=snapshot,
    )

    await db.commit()

    return OrderPreviewResponse(
        eta_minutes=eta,
        eta_basis=basis,
        max_total=cart.max_total,
        exceeds_default_budget=totals.total > profile.budget,
        confirmation_id=confirmation.id,
        cart_id=cart.id,
        restaurant_id=cart.restaurant_id,
        items=items,
        subtotal=totals.subtotal,
        tax_amount=totals.tax_amount,
        delivery_fee=totals.delivery_fee,
        total_amount=totals.total,
        expires_at=confirmation.expires_at,
        requires_second_confirmation=totals.total > 2000,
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

    cart = await get_cart(db, user_id, lock=True)
    if not cart or cart.id != confirmation.cart_id or cart.version != confirmation.cart_version:
        raise HTTPException(409, "Cart changed after preview. Create a new preview.")
    if confirmation.total_amount <= 2000:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This order does not require a second confirmation.",
        )

    ensure_unexpired(confirmation)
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
