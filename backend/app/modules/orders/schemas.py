from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class PlaceOrderRequest(BaseModel):
    confirmation_id: UUID
    second_confirmation_id: UUID | None = None


class CancelOrderRequest(BaseModel):
    reason: str | None = None


class OrderItemResponse(BaseModel):
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int


class OrderResponse(BaseModel):
    id: UUID
    confirmation_id: UUID
    restaurant_id: str
    status: str
    total_amount: int
    delivery_city: str
    delivery_address: str | None
    eta_minutes: int
    placed_at: datetime

class TrackOrderResponse(BaseModel):
    id: UUID
    status: str
    total_amount: int
    eta_minutes: int
    delivery_city: str
    delivery_address: str | None
    placed_at: datetime
    updated_at: datetime
    delivered_at: datetime | None
    cancellation_reason: str | None
    restaurant_id: str | None = None
    items: list[OrderItemResponse] = []
