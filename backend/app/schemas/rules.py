"""Pydantic schemas for versioned business rules and Rule Replay simulation."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class RuleEntryIn(BaseModel):
    merchant_id: str = Field(default="*", min_length=1, max_length=64)
    gateway: str = Field(default="*", min_length=1, max_length=64)
    payment_channel: str = Field(default="*", min_length=1, max_length=32)
    fee_bps: int = Field(..., ge=0, le=1500)
    fixed_fee_paise: int = Field(default=0, ge=0, le=50000)
    amount_tolerance_paise: int = Field(default=0, ge=0, le=10000)
    fee_tolerance_paise: int = Field(default=100, ge=0, le=10000)
    settlement_window_days: int = Field(default=2, ge=0, le=15)
    priority: int = Field(default=100, ge=1, le=1000)
    notes: str = Field(default="", max_length=300)


class RuleVersionCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    activate: bool = True
    entries: List[RuleEntryIn] = Field(..., min_length=1)


class RuleReplayRequest(BaseModel):
    baseline_run_id: UUID
    draft_entries: List[RuleEntryIn] = Field(..., min_length=1)


class RuleEntryOut(RuleEntryIn):
    id: UUID


class RuleVersionOut(BaseModel):
    id: UUID
    workspace_id: UUID
    version_number: int
    name: str
    description: str
    is_active: bool
    created_by_email: str
    created_at: datetime
    entries: List[RuleEntryOut]


class RuleReplayResponse(BaseModel):
    baseline_run_id: UUID
    baseline_rule_version_id: UUID
    as_of_date: str
    cutoff_ts: str
    snapshot_max_import_id: Optional[int]
    baseline_summary: Dict[str, Any]
    replay_summary: Dict[str, Any]
    deltas: Dict[str, int]
    status_transitions: List[Dict[str, Any]]
    sample_affected_cases: List[Dict[str, Any]]
    mutated_official_state: bool = False
