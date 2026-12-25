from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.dishes.repository import find_restaurant_menu
from app.modules.dishes.schemas import DishResponse, MenuResponse


async def get_restaurant_menu(
    db: AsyncSession,
    restaurant_id: str,
) -> MenuResponse:
    restaurant, dishes = await find_restaurant_menu(
        db=db,
        restaurant_id=restaurant_id,
    )

    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Restaurant not found.",
        )

    return MenuResponse(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        is_open=restaurant.is_open,
        dishes=[
            DishResponse.model_validate(dish)
            for dish in dishes
        ],
        count=len(dishes),
    )