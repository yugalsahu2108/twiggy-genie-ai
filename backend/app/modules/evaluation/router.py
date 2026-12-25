from secrets import token_urlsafe
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from supabase import AsyncClient, AuthError

from app.db.supabase import get_supabase


class EvaluationProfile(BaseModel):
    diet: str = Field(pattern="^(veg|jain|eggetarian|nonveg)$")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=100)
    budget: int = Field(gt=0, le=100000)


router = APIRouter(prefix="/api/eval", tags=["Evaluation"])


@router.post("/token")
async def create_evaluation_token(
    profile: EvaluationProfile,
    supabase: AsyncClient = Depends(get_supabase),
):
    """Create a fresh disposable Supabase user and return its bearer token."""
    email = f"eval-{uuid4().hex}@twiggy-genie.local"
    password = f"Eval-{token_urlsafe(24)}"
    try:
        response = await supabase.auth.sign_up(
            {
                "email": email,
                "password": password,
                "options": {
                    "data": {
                        "user_type": "evaluation",
                        "diet": profile.diet,
                        "allergens": profile.allergens,
                        "city": profile.city,
                        "budget": profile.budget,
                    }
                },
            }
        )
        session = response.session
        if session is None:
            login = await supabase.auth.sign_in_with_password(
                {"email": email, "password": password}
            )
            session = login.session
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Evaluation user could not obtain a session.",
            )
        return {"token": session.access_token}
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to create evaluation token.",
        ) from exc
