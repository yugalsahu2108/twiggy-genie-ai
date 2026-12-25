from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.dishes.models import Dish
from app.modules.restaurants.models import Restaurant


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

    dish_result = await db.execute(
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.rating.desc(), Dish.name.asc())
    )
    dishes = list(dish_result.scalars().all())

    return restaurant, dishes