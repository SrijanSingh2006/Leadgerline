"""Pydantic schemas for exception management and audit history."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class ExceptionUpdateRequest(BaseModel):
    review_status: Literal["OPEN", "IN_REVIEW", "RESOLVED"]
    reason: str = Field(default="", max_length=500)
    note: str = Field(default="", max_length=2000)


class AuditEventOut(BaseModel):
    id: int
    actor_email: str
    old_status: Optional[str] = None
    new_status: str
    action_type: str
    reason: str
    note: str
    created_at: datetime


class ExceptionOut(BaseModel):
    id: UUID
    run_id: UUID
    level: str
    payment_result_id: Optional[int] = None
    settlement_result_id: Optional[int] = None
    merchant_id: str
    gateway: str
    reference_key: str
    exception_code: str
    reason_summary: str
    signed_variance_paise: int
    exposure_paise: int
    age_days: int
    recommendation: str
    review_status: str
    latest_reason: str
    latest_note: str
    resolved_by_email: Optional[str] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class ExceptionDetailResponse(BaseModel):
    exception: ExceptionOut
    evidence: Dict[str, Any]
    audit_events: List[AuditEventOut]
