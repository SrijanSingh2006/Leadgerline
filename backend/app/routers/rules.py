"""Versioned rules and non-mutating Rule Replay endpoints."""

from typing import Dict, List

from fastapi import APIRouter, Depends, status

from app.db import get_db_conn
from app.routers.auth import get_current_user
from app.schemas.rules import (
    RuleReplayRequest,
    RuleReplayResponse,
    RuleVersionCreateRequest,
    RuleVersionOut,
)
from app.services.rules_service import create_rule_version, list_rule_versions, replay_rule_draft

router = APIRouter(prefix="/api/rules", tags=["rules"])


@router.get("", response_model=List[RuleVersionOut])
def get_rules(user: Dict = Depends(get_current_user)) -> List[RuleVersionOut]:
    with get_db_conn() as conn:
        rows = list_rule_versions(conn, user["workspace_id"])
    return [RuleVersionOut(**r) for r in rows]


@router.post("", response_model=RuleVersionOut, status_code=status.HTTP_201_CREATED)
def post_rule_version(
    payload: RuleVersionCreateRequest,
    user: Dict = Depends(get_current_user),
) -> RuleVersionOut:
    with get_db_conn() as conn:
        row = create_rule_version(
            conn,
            workspace_id=user["workspace_id"],
            user_id=user["user_id"],
            name=payload.name,
            description=payload.description,
            activate=payload.activate,
            entries=payload.entries,
        )
    return RuleVersionOut(**row)


@router.post("/replay", response_model=RuleReplayResponse)
def post_rule_replay(
    payload: RuleReplayRequest,
    user: Dict = Depends(get_current_user),
) -> RuleReplayResponse:
    result = replay_rule_draft(
        workspace_id=user["workspace_id"],
        user_id=user["user_id"],
        actor_email=user["email"],
        baseline_run_id=payload.baseline_run_id,
        draft_entries=payload.draft_entries,
    )
    return RuleReplayResponse(**result)
