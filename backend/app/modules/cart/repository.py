from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.modules.cart.models import Cart, CartItem
from app.modules.dishes.models import Dish
from app.modules.users.models import Profile


async def get_cart(
    db: AsyncSession,
    user_id: UUID,
    *,
    lock: bool = False,
) -> Cart | None:
    if lock:
        # Read the lines only after any concurrent edit or placement commits.
        await db.scalar(select(Cart.id).where(Cart.user_id == user_id).with_for_update())
    result = await db.execute(
        select(Cart)
        .execution_options(populate_existing=lock)
        .options(
            joinedload(Cart.items).joinedload(CartItem.dish)
        )
        .where(Cart.user_id == user_id)
    )

    return result.unique().scalar_one_or_none()


async def get_or_create_cart(
    db: AsyncSession,
    user_id: UUID,
) -> Cart:
    cart = await get_cart(db, user_id, lock=True)

    if cart is not None:
        return cart

    cart = Cart(user_id=user_id, items=[])
    db.add(cart)
    await db.flush()
    return cart


async def get_dish(
    db: AsyncSession,
    dish_id: str,
) -> Dish | None:
    result = await db.execute(
        select(Dish).where(Dish.id == dish_id)
    )

    return result.scalar_one_or_none()


async def get_user_profile(
    db: AsyncSession,
    user_id: UUID,
) -> Profile | None:
    result = await db.execute(
        select(Profile).where(Profile.user_id == user_id)
        .execution_options(populate_existing=True).with_for_update(read=True)
    )

    return result.scalar_one_or_none()
