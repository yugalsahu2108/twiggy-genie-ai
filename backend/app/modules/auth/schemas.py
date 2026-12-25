from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
)


class SignupRequest(BaseModel):
    """Validate user registration details."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(
        min_length=2,
        max_length=150,
    )

    email: EmailStr

    password: SecretStr = Field(
        min_length=8,
        max_length=128,
    )

    @field_validator("full_name", mode="before")
    @classmethod
    def validate_full_name(cls, value):
        if isinstance(value, str):
            return value.strip()

        return value


class LoginRequest(BaseModel):
    """Validate user login credentials."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    password: SecretStr = Field(
        min_length=1,
        max_length=128,
    )


class SignupResponse(BaseModel):
    """Response returned after a signup request."""

    message: str
    email_confirmation_required: bool


class UserResponse(BaseModel):
    """Publicly returnable details of the current user."""

    id: UUID
    email: EmailStr


class LoginResponse(BaseModel):
    """Response returned after successful login."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse