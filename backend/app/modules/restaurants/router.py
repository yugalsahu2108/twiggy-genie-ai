from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.restaurants.schemas import RestaurantSearchResponse
from app.modules.restaurants.service import search_restaurants


router = APIRouter(
    prefix="/api/restaurants",
    tags=["Restaurants"],
)


@router.get(
    "/search",
    response_model=RestaurantSearchResponse,
)
async def search_restaurant_catalog(
    q: str | None = Query(default=None, max_length=150),
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    diet: str | None = Query(
        default=None,
        pattern="^(veg|jain|eggetarian|nonveg)$",
    ),
    max_price: int | None = Query(default=None, gt=0),
    price_band: int | None = Query(default=None, ge=1, le=4),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, gt=0),
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> RestaurantSearchResponse:
    return await search_restaurants(
        db=db,
        q=q,
        city=city,
        cuisine=cuisine,
        diet=diet,
        max_price=max_price,
        price_band=price_band,
        min_rating=min_rating,
        max_eta=max_eta,
        latitude=latitude,
        longitude=longitude,
        limit=limit,
        offset=offset,
    )
