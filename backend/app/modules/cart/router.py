from uuid import UUID

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

#from app.core.security import get_current_user
from app.core.security import get_current_app_user
from app.db.database import get_db
from app.modules.cart.schemas import (
    AddCartItemRequest,
    CartResponse,
    UpdateCartItemRequest,
)
from app.modules.cart.service import (
    add_item_to_cart,
    update_cart_item,
    remove_cart_item,
    view_user_cart,
)


router = APIRouter(
    prefix="/api/cart",
    tags=["Cart"],
)


def authenticated_user_id(user) -> UUID:
    return user.id


@router.get(
    "",
    response_model=CartResponse,
)
async def view_cart(
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await view_user_cart(
        db=db,
        user_id=authenticated_user_id(user),
    )


@router.post(
    "/items",
    response_model=CartResponse,
)
async def add_to_cart(
    payload: AddCartItemRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await add_item_to_cart(
        db=db,
        user_id=authenticated_user_id(user),
        payload=payload,
    )


@router.patch(
    "/items/{dish_id}",
    response_model=CartResponse,
)
async def update_cart(
    payload: UpdateCartItemRequest,
    dish_id: str = Path(min_length=1, max_length=10),
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await update_cart_item(
        db=db,
        user_id=authenticated_user_id(user),
        dish_id=dish_id,
        payload=payload,
    )


@router.delete(
    "/items/{dish_id}",
    response_model=CartResponse,
    status_code=status.HTTP_200_OK,
)
async def remove_from_cart(
    dish_id: str = Path(min_length=1, max_length=10),
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    return await remove_cart_item(
        db=db,
        user_id=authenticated_user_id(user),
        dish_id=dish_id,
    )
