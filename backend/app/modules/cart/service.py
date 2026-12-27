from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.guardrails.allergens import find_allergen_conflicts
from app.guardrails.budget import check_cart_budget
from app.guardrails.diet import is_diet_compatible
from app.modules.cart.models import CartItem
from app.modules.cart.repository import (
    get_cart,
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
        max_total=cart.max_total,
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

    return build_cart_response(cart)


async def add_item_to_cart(
    db: AsyncSession,
    user_id: UUID,
    payload: AddCartItemRequest,
    *,
    commit: bool = True,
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

    merge_cart_dish(cart, dish, payload.quantity)
    check_cart_budget(cart, payload.max_total)
    if commit:
        await db.commit()
    else:
        await db.flush()
    return build_cart_response(cart)


class CartRestaurantConflict(HTTPException):
    def __init__(self):
        super().__init__(409, "A cart can contain dishes from only one restaurant.")


def merge_cart_dish(cart, dish, quantity: int) -> None:
    """Merge a validated line. Checkout enforces confirmation on the final total."""
    if cart.restaurant_id not in (None, dish.restaurant_id):
        raise CartRestaurantConflict()
    cart.restaurant_id = dish.restaurant_id

    item = next((line for line in cart.items if line.dish_id == dish.id), None)

    if item is None:
        cart.items.append(
            CartItem(
                dish_id=dish.id,
                dish=dish,
                quantity=quantity,
            )
        )
    else:
        if item.quantity + quantity > 20:
            raise HTTPException(409, "Choose at most 20 portions of a dish including your cart.")
        item.quantity += quantity

    cart.version += 1


async def update_cart_item(
    db: AsyncSession,
    user_id: UUID,
    dish_id: str,
    payload: UpdateCartItemRequest,
    *,
    commit: bool = True,
) -> CartResponse:
    cart = await get_cart(db, user_id, lock=True)

    if cart is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart not found.",
        )

    item = next((line for line in cart.items if line.dish_id == dish_id), None)

    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart item not found.",
        )

    dish = item.dish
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

    item.quantity = payload.quantity
    cart.version += 1
    check_cart_budget(cart, payload.max_total)

    if commit:
        await db.commit()
    else:
        await db.flush()

    return build_cart_response(cart)


async def remove_cart_item(
    db: AsyncSession,
    user_id: UUID,
    dish_id: str,
    commit: bool = True,
    *,
    replacing: bool = False,
) -> CartResponse:
    cart = await get_cart(db, user_id, lock=True)
    if cart is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart not found.")

    item = next((line for line in cart.items if line.dish_id == dish_id), None)
    if item is None:
        # Repeated removals should reconcile the client with the current cart.
        return build_cart_response(cart)

    # delete-orphan persists the removal and keeps the loaded collection in sync.
    cart.items.remove(item)
    cart.version += 1
    if not cart.items:
        cart.restaurant_id = None
        if not replacing:
            cart.max_total = None
    if commit:
        await db.commit()
    else:
        await db.flush()
    return build_cart_response(cart)
