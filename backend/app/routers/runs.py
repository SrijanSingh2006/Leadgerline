"""Reconciliation runs management & manual execution endpoints."""

from typing import Dict, List
from uuid import UUID

from fastapi import APIRouter, Depends

from app.db import get_db_conn
from app.routers.auth import get_current_user
from app.schemas.recon import RunOut, RunReconciliationRequest
from app.services.recon_service import execute_reconciliation_run, get_run_by_id, list_runs

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("", response_model=List[RunOut])
def get_runs(user: Dict = Depends(get_current_user)) -> List[RunOut]:
    with get_db_conn() as conn:
        rows = list_runs(conn, user["workspace_id"])
    return [RunOut(**r) for r in rows]


@router.post("", response_model=RunOut)
def trigger_run(
    payload: RunReconciliationRequest,
    user: Dict = Depends(get_current_user),
) -> RunOut:
    run = execute_reconciliation_run(
        workspace_id=user["workspace_id"],
        triggered_by=user["user_id"],
        actor_email=user["email"],
        as_of_date=payload.as_of_date,
        cutoff_ts=payload.cutoff_ts,
        rule_version_id=payload.rule_version_id,
        snapshot_max_import_id=payload.snapshot_max_import_id,
        run_mode="MANUAL",
    )
    return RunOut(**run)


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: UUID, user: Dict = Depends(get_current_user)) -> RunOut:
    with get_db_conn() as conn:
        row = get_run_by_id(conn, user["workspace_id"], run_id)
    return RunOut(**row)
