from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.evaluation.session import EvaluationSession, token_digest
from app.modules.users.models import Profile, User


class EvaluationProfile(BaseModel):
    diet: str = Field(pattern="^(veg|jain|eggetarian|nonveg)$")
    allergens: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]] = Field(default_factory=list, max_length=30)
    city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    budget: int = Field(gt=0, le=100000)


class EvaluationToken(BaseModel):
    token: str


router = APIRouter(prefix="/api/eval", tags=["Evaluation"])


@router.post("/token")
async def create_evaluation_token(
    profile: EvaluationProfile, response: Response, db: AsyncSession = Depends(get_db),
) -> EvaluationToken:
    """Issue a one-hour token only after the supplied profile is durable."""
    token = "eval_" + token_urlsafe(32)
    user = User(user_type="evaluation", is_active=True)
    db.add(user)
    await db.flush()
    db.add(Profile(
        user_id=user.id, full_name="Twiggy Evaluation", address=f"Evaluation address, {profile.city}",
        **profile.model_dump(),
    ))
    db.add(EvaluationSession(
        token_hash=token_digest(token), user_id=user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    ))
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return EvaluationToken(token=token)
