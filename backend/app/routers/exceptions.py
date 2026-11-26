"""Exception queue, detail evidence, review status transitions, and audit timeline router."""

from typing import Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.db import get_db_conn
from app.routers.auth import get_current_user
from app.schemas.exceptions import ExceptionDetailResponse, ExceptionUpdateRequest
from app.services.exceptions_service import (
    get_exception_detail,
    list_exceptions,
    update_exception_review,
)

router = APIRouter(prefix="/api/exceptions", tags=["exceptions"])


@router.get("")
def get_exceptions(
    run_id: Optional[UUID] = Query(default=None),
    review_status: Optional[str] = Query(default=None),
    level: Optional[str] = Query(default=None),
    gateway: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=100),
    sort_by: str = Query(default="exposure_paise"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1, le=5000),
    page_size: int = Query(default=25, ge=5, le=100),
    user: Dict = Depends(get_current_user),
) -> dict:
    with get_db_conn() as conn:
        return list_exceptions(
            conn,
            workspace_id=user["workspace_id"],
            run_id=run_id,
            review_status=review_status,
            level=level,
            gateway=gateway,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )


@router.get("/{exception_id}", response_model=ExceptionDetailResponse)
def get_exception(exception_id: UUID, user: Dict = Depends(get_current_user)) -> ExceptionDetailResponse:
    with get_db_conn() as conn:
        data = get_exception_detail(conn, user["workspace_id"], exception_id)
    return ExceptionDetailResponse(**data)


@router.patch("/{exception_id}/review", response_model=ExceptionDetailResponse)
def patch_exception_review(
    exception_id: UUID,
    payload: ExceptionUpdateRequest,
    user: Dict = Depends(get_current_user),
) -> ExceptionDetailResponse:
    with get_db_conn() as conn:
        data = update_exception_review(
            conn,
            workspace_id=user["workspace_id"],
            exception_id=exception_id,
            actor_user_id=user["user_id"],
            actor_email=user["email"],
            new_status=payload.review_status,
            reason=payload.reason,
            note=payload.note,
        )
    return ExceptionDetailResponse(**data)
