from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.modules.users.models import Profile, User
from app.modules.users.schemas import ProfileResponse, ProfileUpdateRequest


router = APIRouter(prefix="/api/profile", tags=["Profile"])


@router.get("", response_model=ProfileResponse)
async def get_profile(
    user: User = Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await db.get(Profile, user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found.")
    return profile


@router.patch("", response_model=ProfileResponse)
async def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await db.get(Profile, user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found.")
    changes = payload.model_dump(exclude_unset=True)
    if "latitude" not in changes and any(
        field in changes and changes[field] != getattr(profile, field) for field in ("city", "address")
    ):
        profile.latitude = profile.longitude = None
    for field, value in changes.items():
        setattr(profile, field, value)
    await db.commit()
    await db.refresh(profile)
    return profile
