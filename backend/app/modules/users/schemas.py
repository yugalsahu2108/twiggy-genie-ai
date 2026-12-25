from pydantic import BaseModel, Field


class ProfileResponse(BaseModel):
    full_name: str | None
    city: str
    address: str | None
    diet: str
    allergens: list[str]
    budget: int


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=150)
    city: str = Field(min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    diet: str = Field(pattern="^(any|veg|jain|eggetarian|nonveg)$")
    allergens: list[str] = Field(default_factory=list, max_length=30)
    budget: int = Field(gt=0, le=100000)
