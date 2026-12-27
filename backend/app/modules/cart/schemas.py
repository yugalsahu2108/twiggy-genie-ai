from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AddCartItemRequest(BaseModel):
    max_total: int | None = Field(default=None, gt=0, le=2147483647)
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, ge=1, le=20)


class UpdateCartItemRequest(BaseModel):
    max_total: int | None = Field(default=None, gt=0, le=2147483647)
    quantity: int = Field(ge=1, le=20)


class CartItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int


class CartResponse(BaseModel):
    max_total: int | None = None
    id: UUID
    restaurant_id: str | None
    items: list[CartItemResponse]
    subtotal: int
    item_count: int
