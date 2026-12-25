from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.modules.confirmation.schemas import OrderPreviewResponse
from app.modules.confirmation.service import preview_user_order


router = APIRouter(
    prefix="/api/orders",
    tags=["Orders"],
)


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
)
async def preview_order(
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> OrderPreviewResponse:
    return await preview_user_order(
        db=db,
        user_id=UUID(str(user.id)),
    )