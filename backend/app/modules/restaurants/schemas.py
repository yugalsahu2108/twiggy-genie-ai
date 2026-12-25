from pydantic import BaseModel, ConfigDict


class RestaurantSearchResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    description: str
    rating: float
    is_open: bool
    price_band: int
    min_dish_price: int | None = None
    estimated_eta_minutes: int | None = None


class RestaurantSearchResponse(BaseModel):
    restaurants: list[RestaurantSearchResult]
    count: int