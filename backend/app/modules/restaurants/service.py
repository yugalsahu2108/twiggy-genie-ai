from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.restaurants.repository import find_restaurants
from app.modules.restaurants.schemas import (
    RestaurantSearchResponse,
    RestaurantSearchResult,
)
from app.utils.eta import delivery_point, estimate_eta_minutes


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
    if (latitude is None) != (longitude is None) or (
        latitude is not None and not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
    ):
        raise HTTPException(400, "Provide a valid latitude and longitude together.")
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
        lat, lng, basis = delivery_point(restaurant.city, latitude, longitude)
        estimated_eta = estimate_eta_minutes(
            prep_minutes=min_prep_minutes or 0,
            restaurant_latitude=restaurant.lat,
            restaurant_longitude=restaurant.lng,
            customer_latitude=lat,
            customer_longitude=lng,
        )

        if max_eta is not None and (basis == "prep_only" or estimated_eta > max_eta):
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
                eta_basis=basis,
                travel_minutes=estimated_eta - (min_prep_minutes or 0) if lat is not None else None,
            )
        )

    if max_eta is not None:
        restaurants = restaurants[offset:offset + limit]

    return RestaurantSearchResponse(
        restaurants=restaurants,
        count=len(restaurants),
    )
