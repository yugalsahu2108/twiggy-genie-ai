from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.dishes.models import Dish
from app.modules.restaurants.models import Restaurant


async def find_restaurants(
    db: AsyncSession,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    max_price: int | None = None,
    price_band: int | None = None,
    min_rating: float | None = None,
    limit: int = 20,
    offset: int = 0,
):
    dish_filters = []

    if diet == "veg":
        dish_filters.append(Dish.veg_type == "veg")
    elif diet == "eggetarian":
        dish_filters.append(Dish.veg_type.in_(["veg", "egg"]))
    elif diet == "nonveg":
        dish_filters.append(Dish.veg_type == "nonveg")
    elif diet == "jain":
        dish_filters.append(Dish.jain_friendly.is_(True))

    statement: Select = (
        select(
            Restaurant,
            func.min(Dish.price).label("min_dish_price"),
            func.min(Dish.prep_minutes).label("min_prep_minutes"),
        )
        .outerjoin(Dish, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True))
    )

    if city:
        statement = statement.where(
            func.lower(Restaurant.city) == city.strip().lower()
        )

    if cuisine:
        statement = statement.where(
            func.lower(Restaurant.cuisine).contains(cuisine.strip().lower())
        )

    if diet:
        statement = statement.where(
            Restaurant.id.in_(
                select(Dish.restaurant_id)
                .where(*dish_filters)
                .distinct()
            )
        )

    if max_price is not None:
        statement = statement.where(
            Restaurant.id.in_(
                select(Dish.restaurant_id)
                .where(Dish.price <= max_price)
            )
        )

    if price_band is not None:
        statement = statement.where(Restaurant.price_band <= price_band)

    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)

    statement = (
        statement
        .group_by(Restaurant.id)
        .order_by(Restaurant.rating.desc())
        .limit(limit)
        .offset(offset)
    )

    result = await db.execute(statement)
    return result.all()