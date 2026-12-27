from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.dishes.models import Dish
from app.modules.restaurants.models import Restaurant


async def find_menu_dishes(db: AsyncSession, restaurant_ids: list[str]) -> list[Dish]:
    """Read the same catalog for a single menu or a batch of search candidates."""
    if not restaurant_ids:
        return []
    result = await db.execute(
        select(Dish).where(Dish.restaurant_id.in_(restaurant_ids))
        .order_by(Dish.rating.desc(), Dish.name.asc(), Dish.id)
    )
    return list(result.scalars().all())


async def find_restaurant_menu(
    db: AsyncSession,
    restaurant_id: str,
):
    restaurant_result = await db.execute(
        select(Restaurant).where(Restaurant.id == restaurant_id)
    )
    restaurant = restaurant_result.scalar_one_or_none()

    if restaurant is None:
        return None, []

    return restaurant, await find_menu_dishes(db, [restaurant_id])
