from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.guardrails.allergens import find_allergen_conflicts
from app.guardrails.budget import requires_budget_confirmation
from app.guardrails.diet import is_diet_compatible
from app.modules.cart.models import CartItem
from app.modules.cart.repository import (
    get_cart,
    get_cart_item,
    get_dish,
    get_or_create_cart,
    get_user_profile,
)
from app.modules.cart.schemas import (
    AddCartItemRequest,
    CartItemResponse,
    CartResponse,
    UpdateCartItemRequest,
)


def build_cart_response(cart) -> CartResponse:
    items = []
    subtotal = 0
    item_count = 0

    for item in cart.items:
        line_total = item.quantity * item.dish.price
        subtotal += line_total
        item_count += item.quantity

        items.append(
            CartItemResponse(
                id=item.id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                quantity=item.quantity,
                unit_price=item.dish.price,
                line_total=line_total,
            )
        )

    return CartResponse(
        id=cart.id,
        restaurant_id=cart.restaurant_id,
        items=items,
        subtotal=subtotal,
        item_count=item_count,
    )


async def view_user_cart(
    db: AsyncSession,
    user_id: UUID,
) -> CartResponse:
    cart = await get_cart(db, user_id)

    if cart is None:
        cart = await get_or_create_cart(db, user_id)
        await db.commit()
        cart = await get_cart(db, user_id)

    return build_cart_response(cart)


async def add_item_to_cart(
    db: AsyncSession,
    user_id: UUID,
    payload: AddCartItemRequest,
) -> CartResponse:
    dish = await get_dish(db, payload.dish_id)

    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dish not found.",
        )

    profile = await get_user_profile(db, user_id)

    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )

    if not is_diet_compatible(
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=dish.jain_friendly,
        user_diet=profile.diet,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dish does not match the user's diet.",
        )

    conflicts = find_allergen_conflicts(
        dish_allergens=dish.allergens,
        user_allergens=profile.allergens,
    )

    if conflicts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Dish contains an allergen from the user's profile.",
                "allergens": conflicts,
            },
        )

    cart = await get_or_create_cart(db, user_id)

    if (
        cart.restaurant_id is not None
        and cart.restaurant_id != dish.restaurant_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A cart can contain dishes from only one restaurant.",
        )

    current_subtotal = sum(
        item.quantity * item.dish.price
        for item in cart.items
    )

    additional_amount = dish.price * payload.quantity

    if requires_budget_confirmation(
        current_subtotal=current_subtotal,
        additional_amount=additional_amount,
        user_budget=profile.budget,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cart total requires budget confirmation.",
        )

    cart.restaurant_id = dish.restaurant_id

    item = await get_cart_item(db, cart.id, dish.id)

    if item is None:
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=payload.quantity,
            )
        )
    else:
        item.quantity += payload.quantity

    cart.version += 1

    await db.commit()

    refreshed_cart = await get_cart(db, user_id)
    return build_cart_response(refreshed_cart)


async def update_cart_item(
    db: AsyncSession,
    user_id: UUID,
    dish_id: str,
    payload: UpdateCartItemRequest,
) -> CartResponse:
    cart = await get_cart(db, user_id)

    if cart is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart not found.",
        )

    item = await get_cart_item(db, cart.id, dish_id)

    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart item not found.",
        )

    dish = await get_dish(db, dish_id)
    profile = await get_user_profile(db, user_id)

    if dish is None or profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dish or user profile not found.",
        )

    if not is_diet_compatible(
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=dish.jain_friendly,
        user_diet=profile.diet,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dish does not match the user's diet.",
        )

    conflicts = find_allergen_conflicts(
        dish_allergens=dish.allergens,
        user_allergens=profile.allergens,
    )

    if conflicts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Dish contains an allergen from the user's profile.",
                "allergens": conflicts,
            },
        )

    subtotal_without_item = sum(
        cart_item.quantity * cart_item.dish.price
        for cart_item in cart.items
        if cart_item.dish_id != dish_id
    )

    if requires_budget_confirmation(
        current_subtotal=subtotal_without_item,
        additional_amount=dish.price * payload.quantity,
        user_budget=profile.budget,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cart total requires budget confirmation.",
        )

    item.quantity = payload.quantity
    cart.version += 1

    await db.commit()

    refreshed_cart = await get_cart(db, user_id)
    return build_cart_response(refreshed_cart)