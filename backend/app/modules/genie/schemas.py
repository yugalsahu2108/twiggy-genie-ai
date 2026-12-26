from typing import Annotated

from pydantic import BaseModel, Field

from app.modules.restaurants.schemas import RestaurantSearchResult


class GenieSearchRequest(BaseModel):
    prompt: str = Field(min_length=2, max_length=300)
    context: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=8)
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


class GenieRecommendationInput(BaseModel):
    id: str
    name: str
    rating: float = 0


class GenieAgentRequest(GenieSearchRequest):
    recommendations: list[GenieRecommendationInput] = Field(default_factory=list, max_length=20)
    state: dict[str, str] = Field(default_factory=dict, max_length=8)


class GenieAgentResponse(BaseModel):
    reply: str
    action: str
    trace: list[str] = Field(default_factory=list)
    filters: dict[str, str | int | float] = Field(default_factory=dict)
    restaurants: list["GenieRestaurantResult"] = Field(default_factory=list)
    state: dict[str, str] = Field(default_factory=dict)


class GenieFeaturedDish(BaseModel):
    id: str
    name: str
    price: int


class GenieRestaurantResult(RestaurantSearchResult):
    featured_dish: GenieFeaturedDish | None = None
