"""Pydantic schemas for reconciliation runs, dashboard KPIs, and drill-downs."""

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class RunReconciliationRequest(BaseModel):
    as_of_date: Optional[date] = None
    cutoff_ts: Optional[datetime] = None
    rule_version_id: Optional[UUID] = None
    snapshot_max_import_id: Optional[int] = None


class RunOut(BaseModel):
    id: UUID
    workspace_id: UUID
    rule_version_id: UUID
    rule_version_number: Optional[int] = None
    rule_version_name: Optional[str] = None
    run_mode: str
    status: str
    as_of_date: date
    cutoff_ts: datetime
    snapshot_max_import_id: Optional[int] = None
    snapshot_manifest: Dict[str, Any]
    summary_metrics: Dict[str, Any]
    triggered_by_email: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None
    error_message: Optional[str] = None


class DashboardTrendPoint(BaseModel):
    payment_date: date
    gateway: str
    total_payments: int
    matched_payments: int
    ledger_gross_paise: int
    gw_gross_paise: int
    expected_fee_paise: int
    actual_fee_paise: int
    net_fee_variance_paise: int


class GatewayBreakdownItem(BaseModel):
    gateway: str
    payment_total: int
    payment_matched: int
    settlement_total: int
    settlement_matched: int
    expected_bank_credit_paise: int
    actual_bank_deposit_paise: int
    bank_variance_paise: int


class DashboardSummaryResponse(BaseModel):
    run: Optional[RunOut] = None
    available_runs: List[RunOut]
    trend: List[DashboardTrendPoint]
    gateway_breakdown: List[GatewayBreakdownItem]
    exception_breakdown: List[Dict[str, Any]]
    feed_counts: Dict[str, int]
    synthetic_notice: str = (
        "All transactions, settlement batches, and bank statements in this demo workspace are synthetic."
    )


class PaginatedPaymentsResponse(BaseModel):
    items: List[Dict[str, Any]]
    total: int
    page: int
    page_size: int


class PaginatedSettlementsResponse(BaseModel):
    items: List[Dict[str, Any]]
    total: int
    page: int
    page_size: int
