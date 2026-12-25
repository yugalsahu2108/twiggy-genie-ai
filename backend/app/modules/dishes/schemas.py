from pydantic import BaseModel, ConfigDict


class DishResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float


class MenuResponse(BaseModel):
    restaurant_id: str
    restaurant_name: str
    is_open: bool
    dishes: list[DishResponse]
    count: int