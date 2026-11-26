"""Dashboard, Level A payment reconciliation, and Level B settlement reconciliation endpoints."""

from typing import Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.db import get_db_conn
from app.routers.auth import get_current_user
from app.schemas.recon import (
    DashboardSummaryResponse,
    PaginatedPaymentsResponse,
    PaginatedSettlementsResponse,
)
from app.services.recon_service import (
    get_dashboard_summary,
    get_payment_result_detail,
    get_settlement_result_detail,
    list_payment_results,
    list_settlement_results,
)

router = APIRouter(prefix="/api/recon", tags=["reconciliation"])


@router.get("/dashboard", response_model=DashboardSummaryResponse)
def dashboard_summary(
    run_id: Optional[UUID] = Query(default=None),
    user: Dict = Depends(get_current_user),
) -> DashboardSummaryResponse:
    with get_db_conn() as conn:
        data = get_dashboard_summary(conn, user["workspace_id"], run_id)
    return DashboardSummaryResponse(**data)


@router.get("/payments", response_model=PaginatedPaymentsResponse)
def get_payment_results(
    run_id: UUID = Query(...),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    gateway: Optional[str] = Query(default=None),
    channel: Optional[str] = Query(default=None),
    batch_ref: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=100),
    sort_by: str = Query(default="payment_date"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1, le=5000),
    page_size: int = Query(default=25, ge=5, le=100),
    user: Dict = Depends(get_current_user),
) -> PaginatedPaymentsResponse:
    with get_db_conn() as conn:
        data = list_payment_results(
            conn,
            workspace_id=user["workspace_id"],
            run_id=run_id,
            status_filter=status_filter,
            gateway=gateway,
            channel=channel,
            batch_ref=batch_ref,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )
    return PaginatedPaymentsResponse(**data)


@router.get("/payments/{result_id}")
def get_payment_detail(result_id: int, user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        return get_payment_result_detail(conn, user["workspace_id"], result_id)


@router.get("/settlements", response_model=PaginatedSettlementsResponse)
def get_settlement_results(
    run_id: UUID = Query(...),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    gateway: Optional[str] = Query(default=None),
    flag_filter: Optional[str] = Query(default=None, alias="flag"),
    search: Optional[str] = Query(default=None, max_length=100),
    sort_by: str = Query(default="batch_payment_date"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1, le=5000),
    page_size: int = Query(default=25, ge=5, le=100),
    user: Dict = Depends(get_current_user),
) -> PaginatedSettlementsResponse:
    with get_db_conn() as conn:
        data = list_settlement_results(
            conn,
            workspace_id=user["workspace_id"],
            run_id=run_id,
            status_filter=status_filter,
            gateway=gateway,
            flag_filter=flag_filter,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )
    return PaginatedSettlementsResponse(**data)


@router.get("/settlements/{result_id}")
def get_settlement_detail(result_id: int, user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        return get_settlement_result_detail(conn, user["workspace_id"], result_id)
