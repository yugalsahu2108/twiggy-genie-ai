from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.dishes.schemas import MenuResponse
from app.modules.dishes.service import get_restaurant_menu


router = APIRouter(
    prefix="/api/restaurants",
    tags=["Menus"],
)


@router.get(
    "/{restaurant_id}/menu",
    response_model=MenuResponse,
)
async def get_menu(
    restaurant_id: str,
    db: AsyncSession = Depends(get_db),
) -> MenuResponse:
    return await get_restaurant_menu(
        db=db,
        restaurant_id=restaurant_id,
    )