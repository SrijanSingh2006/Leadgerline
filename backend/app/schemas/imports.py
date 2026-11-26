"""Pydantic schemas for CSV imports, previews, and quarantine inspection."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel


SourceType = Literal["payments_ledger", "gateway_settlements", "bank_statements"]


class PreviewRowIssue(BaseModel):
    row_number: int
    source_entry_id: Optional[str] = None
    status: Literal["REJECTED", "CONFLICT", "DUPLICATE_EXISTING", "DUPLICATE_IN_FILE"]
    error_code: str
    message: str
    raw_payload: Dict[str, Any]


class ImportPreviewResponse(BaseModel):
    import_batch_id: int
    source_type: SourceType
    filename: str
    file_hash: str
    status: str
    already_committed_identical: bool = False
    existing_batch_id: Optional[int] = None
    total_rows: int
    accepted_rows: int
    rejected_rows: int
    conflict_rows: int
    duplicate_existing_rows: int
    duplicate_in_file_rows: int
    sample_valid_rows: List[Dict[str, Any]]
    issues: List[PreviewRowIssue]


class ImportBatchOut(BaseModel):
    id: int
    workspace_id: UUID
    source_type: SourceType
    filename: str
    file_hash: str
    status: str
    total_rows: int
    accepted_rows: int
    rejected_rows: int
    conflict_rows: int
    duplicate_in_file_rows: int
    error_summary: Optional[str] = None
    uploaded_by_email: str
    created_at: datetime
    committed_at: Optional[datetime] = None


class QuarantineRowOut(BaseModel):
    id: int
    row_number: int
    source_entry_id: Optional[str] = None
    error_code: str
    quarantine_reason: str
    raw_payload: Dict[str, Any]
    created_at: datetime
