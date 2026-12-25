from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class OrderPreviewItem(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int


class OrderPreviewResponse(BaseModel):
    confirmation_id: UUID
    cart_id: UUID
    restaurant_id: str
    items: list[OrderPreviewItem]
    total_amount: int
    expires_at: datetime
    requires_second_confirmation: bool