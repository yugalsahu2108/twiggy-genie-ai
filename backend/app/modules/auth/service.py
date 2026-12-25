import httpx

from fastapi import HTTPException, status
from supabase import AsyncClient, AuthError

from app.modules.auth.schemas import (
    SignupRequest,
    SignupResponse,
    LoginRequest,
    LoginResponse,
    UserResponse,
)


async def signup_user(
    payload: SignupRequest,
    supabase: AsyncClient,
) -> SignupResponse:
    """Register a new user using Supabase Authentication."""

    login_response = SignupResponse(
        message="Please log in with your email and password.",
        email_confirmation_required=False,
    )

    try:
        response = await supabase.auth.sign_up(
            {
                "email": payload.email,
                "password": payload.password.get_secret_value(),
                "options": {
                    "data": {
                        "full_name": payload.full_name,
                    }
                },
            }
        )

        if response.session is None:
            return SignupResponse(
                message="Check your email to confirm your account.",
                email_confirmation_required=True,
            )

        return login_response

    except AuthError as exc:

        if exc.code in {"email_exists", "user_already_exists"}:
            return login_response

        if exc.code == "weak_password":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please choose a stronger password.",
            ) from exc

        if exc.code in {
            "over_request_rate_limit",
            "over_email_send_rate_limit",
        }:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
            ) from exc

        if exc.code == "email_address_not_authorized":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email delivery is currently unavailable.",
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to complete registration.",
        ) from exc

    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is unavailable.",
        ) from exc


async def login_user(
    payload: LoginRequest,
    supabase: AsyncClient,
) -> LoginResponse:
    """Authenticate a user using email and password."""

    try:
        response = await supabase.auth.sign_in_with_password(
            {
                "email": payload.email,
                "password": payload.password.get_secret_value(),
            }
        )

        if not response.user or not response.session:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        user = response.user
        session = response.session

        return LoginResponse(
            access_token=session.access_token,
            refresh_token=session.refresh_token,
            token_type="bearer",
            expires_in=session.expires_in,
            user=UserResponse(
                id=user.id,
                email=user.email,
            ),
        )

    except AuthError as exc:

        if exc.code == "over_request_rate_limit":
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts. Please try again later.",
            ) from exc

        if exc.code == "email_not_confirmed":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please verify your email before logging in.",
            ) from exc

        if exc.code == "invalid_credentials":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            ) from exc

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to authenticate at this time.",
        ) from exc

    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is unavailable.",
        ) from exc