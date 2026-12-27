from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import AsyncClient, AuthError
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.evaluation.session import evaluation_user
from app.modules.users.models import Profile, User

from app.db.supabase import get_supabase


bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    supabase: AsyncClient = Depends(get_supabase),
) -> Any:
    """Validate a Supabase access token and return its user record."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        response = await supabase.auth.get_user(credentials.credentials)
        if response.user is None:
            raise ValueError("No user returned")
        return response.user
    except (AuthError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

async def get_current_app_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    supabase: AsyncClient = Depends(get_supabase),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve a short-lived evaluation session or a regular Supabase account."""
    if credentials and credentials.scheme.lower() == "bearer" and credentials.credentials.startswith("eval_"):
        return await evaluation_user(db, credentials.credentials)
    supabase_user = await get_current_user(credentials, supabase)

    supabase_user_id = UUID(str(supabase_user.id))

    result = await db.execute(
        select(User).where(
            User.supabase_user_id == supabase_user_id
        )
    )
    app_user = result.scalar_one_or_none()

    if app_user is not None:
        if not app_user.is_active:
            raise HTTPException(403, "Account disabled.")
        return app_user

    app_user = User(
        supabase_user_id=supabase_user_id,
        user_type="regular",
        is_active=True,
    )

    db.add(app_user)
    await db.flush()

    profile = Profile(
        user_id=app_user.id,
        full_name=(supabase_user.user_metadata or {}).get("full_name"),
        city="Unknown",
        diet="veg",
        allergens=[],
        budget=500,
    )

    db.add(profile)
    await db.commit()
    await db.refresh(app_user)

    return app_user
