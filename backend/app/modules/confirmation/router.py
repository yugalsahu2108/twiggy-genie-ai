from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.modules.confirmation.schemas import OrderPreviewResponse, SecondConfirmationRequest, SecondConfirmationResponse
from app.modules.confirmation.service import confirm_high_value_order, preview_user_order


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
    max_total: int | None = Query(default=None, gt=0, le=2147483647),
) -> OrderPreviewResponse:
    return await preview_user_order(
        db=db,
        user_id=UUID(str(user.id)),
        max_total=max_total,
    )


@router.post(
    "/preview/confirm",
    response_model=SecondConfirmationResponse,
)
async def confirm_preview(
    payload: SecondConfirmationRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> SecondConfirmationResponse:
    return await confirm_high_value_order(
        db=db,
        user_id=UUID(str(user.id)),
        confirmation_id=payload.confirmation_id,
    )
