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
    eta_minutes: int | None = None
    eta_basis: str | None = None
    max_total: int | None = None
    exceeds_default_budget: bool = False
    confirmation_id: UUID
    cart_id: UUID
    restaurant_id: str
    items: list[OrderPreviewItem]
    subtotal: int
    tax_amount: int
    delivery_fee: int
    total_amount: int
    expires_at: datetime
    requires_second_confirmation: bool


class SecondConfirmationRequest(BaseModel):
    confirmation_id: UUID


class SecondConfirmationResponse(BaseModel):
    confirmation_id: UUID
    second_confirmation_id: UUID
    total_amount: int
    expires_at: datetime
