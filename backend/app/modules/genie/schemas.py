from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from app.modules.confirmation.schemas import OrderPreviewResponse
from app.modules.restaurants.schemas import RestaurantSummary


class GenieSearchRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=300)
    context: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=8)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def paired_location(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide latitude and longitude together.")
        return self


class GenieAddToCartRequest(BaseModel):
    max_total: int | None = Field(default=None, gt=0, le=2147483647)
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, ge=1, le=20)


class GenieSearchResponse(BaseModel):
    memory: str = Field(default="", exclude=True)
    reply: str
    filters: dict[str, str | int | float]
    trace: list[str] = Field(default_factory=list)
    restaurants: list["GenieRestaurantResult"]


class GenieRecommendationInput(BaseModel):
    id: str = Field(min_length=1, max_length=10)
    name: str = Field(max_length=150)
    restaurant_name: str = Field(default="", max_length=150)
    rating: float = Field(default=0, ge=0, le=5)
    price: int | None = Field(default=None, ge=0)


class GenieAgentRequest(GenieSearchRequest):
    card_search: str | None = Field(default=None, max_length=4096)
    # Optional, aligned with context. Only conversational answers belong here.
    replies: list[Annotated[str, Field(max_length=900)]] = Field(default_factory=list, max_length=8)
    recommendations: list[GenieRecommendationInput] = Field(default_factory=list, max_length=20)
    state: dict[str, str] = Field(default_factory=dict, max_length=8)


class GenieAgentResponse(BaseModel):
    tool_calls: list[str] = Field(default_factory=list)
    estimated_tokens: int = 0
    reply: str
    action: str
    placed_order_id: str | None = None
    cart_updated: bool = False
    preview: OrderPreviewResponse | None = None
    preview_restaurant: str | None = None
    trace: list[str] = Field(default_factory=list)
    filters: dict[str, str | int | float] = Field(default_factory=dict)
    restaurants: list["GenieRestaurantResult"] = Field(default_factory=list)
    state: dict[str, str] = Field(default_factory=dict)


class GenieFeaturedDish(BaseModel):
    id: str
    name: str
    price: int
    quantity: int = 1
    estimated_total: int | None = None


class GenieRestaurantResult(RestaurantSummary):
    featured_dish: GenieFeaturedDish | None = None
