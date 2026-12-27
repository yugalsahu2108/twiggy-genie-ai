from pydantic import BaseModel, ConfigDict


class RestaurantSummary(BaseModel):
    """Only structured catalog fields cross the assistant boundary."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    price_band: int
    min_dish_price: int | None = None
    estimated_eta_minutes: int | None = None
    travel_minutes: int | None = None
    eta_basis: str = "prep_only"


class RestaurantSearchResult(RestaurantSummary):
    description: str


class AssistantSearchResponse(BaseModel):
    restaurants: list[RestaurantSummary]
    count: int


class RestaurantSearchResponse(BaseModel):
    restaurants: list[RestaurantSearchResult]
    count: int
