from pydantic import BaseModel, Field, model_validator


class ProfileResponse(BaseModel):
    latitude: float | None = None
    longitude: float | None = None
    full_name: str | None
    city: str
    address: str | None
    diet: str
    allergens: list[str]
    budget: int


class ProfileUpdateRequest(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    full_name: str | None = Field(default=None, max_length=150)
    city: str = Field(min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    # Address-only PATCH requests omit preferences. The router uses exclude_unset.
    diet: str = Field(default="any", pattern="^(any|veg|jain|eggetarian|nonveg)$")
    allergens: list[str] = Field(default_factory=list, max_length=30)
    budget: int = Field(default=500, gt=0, le=100000)

    @model_validator(mode="after")
    def check_pin(self):
        supplied = self.model_fields_set & {"latitude", "longitude"}
        if len(supplied) == 1 or (self.latitude is None) != (self.longitude is None):
            raise ValueError("Set or clear both delivery coordinates together.")
        return self
