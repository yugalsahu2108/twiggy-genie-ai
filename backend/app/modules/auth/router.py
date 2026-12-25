from fastapi import APIRouter, Depends, status
from supabase import AsyncClient

from app.db.supabase import get_supabase

from app.modules.auth.schemas import (
    SignupRequest,
    SignupResponse,
    LoginRequest,
    LoginResponse,
)

from app.modules.auth.service import (
    signup_user,
    login_user,
)
from app.core.security import get_current_user


router = APIRouter(
    prefix="/api/auth",
    tags=["Authentication"],
)


@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_200_OK,
    summary="Register a new user",
)
async def signup(
    payload: SignupRequest,
    supabase: AsyncClient = Depends(get_supabase),
) -> SignupResponse:
    """Register a user using email and password."""

    return await signup_user(
        payload=payload,
        supabase=supabase,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
    summary="Login an existing user",
)
async def login(
    payload: LoginRequest,
    supabase: AsyncClient = Depends(get_supabase),
) -> LoginResponse:
    """Authenticate a user and return session tokens."""

    return await login_user(
        payload=payload,
        supabase=supabase,
    )


@router.get(
    "/me",
    summary="Get the currently authenticated Supabase user",
)
async def current_user(user=Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "user_metadata": user.user_metadata or {},
    }
