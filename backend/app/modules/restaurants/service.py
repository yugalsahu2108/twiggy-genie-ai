from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.restaurants.repository import find_restaurants
from app.modules.restaurants.schemas import (
    RestaurantSearchResponse,
    RestaurantSearchResult,
)
from app.utils.eta import estimate_eta_minutes


async def search_restaurants(
    db: AsyncSession,
    *,
    q: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    max_price: int | None = None,
    price_band: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    limit: int = 20,
    offset: int = 0,
) -> RestaurantSearchResponse:
    rows = await find_restaurants(
        db,
        q=q,
        city=city,
        cuisine=cuisine,
        diet=diet,
        max_price=max_price,
        price_band=price_band,
        min_rating=min_rating,
        limit=limit if max_eta is None else None,
        offset=offset if max_eta is None else 0,
    )

    restaurants = []

    for restaurant, min_dish_price, min_prep_minutes in rows:
        estimated_eta = estimate_eta_minutes(
            prep_minutes=min_prep_minutes or 0,
            restaurant_latitude=restaurant.lat,
            restaurant_longitude=restaurant.lng,
            customer_latitude=latitude,
            customer_longitude=longitude,
        )

        if max_eta is not None and estimated_eta > max_eta:
            continue

        restaurants.append(
            RestaurantSearchResult(
                id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                cuisine=restaurant.cuisine,
                description=restaurant.description,
                rating=restaurant.rating,
                is_open=restaurant.is_open,
                price_band=restaurant.price_band,
                min_dish_price=min_dish_price,
                estimated_eta_minutes=estimated_eta,
                travel_minutes=(estimated_eta - (min_prep_minutes or 0)
                                if latitude is not None and longitude is not None else None),
            )
        )

    if max_eta is not None:
        restaurants = restaurants[offset:offset + limit]

    return RestaurantSearchResponse(
        restaurants=restaurants,
        count=len(restaurants),
    )
