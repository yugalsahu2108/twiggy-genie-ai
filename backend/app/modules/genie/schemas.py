from pydantic import BaseModel, Field

from app.modules.restaurants.schemas import RestaurantSearchResult


class GenieSearchRequest(BaseModel):
    prompt: str = Field(min_length=2, max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class GenieAddToCartRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, ge=1, le=20)


class GenieSearchResponse(BaseModel):
    reply: str
    filters: dict[str, str | int | float]
    trace: list[str] = Field(default_factory=list)
    restaurants: list["GenieRestaurantResult"]


class GenieFeaturedDish(BaseModel):
    id: str
    name: str
    price: int


class GenieRestaurantResult(RestaurantSearchResult):
    featured_dish: GenieFeaturedDish | None = None
