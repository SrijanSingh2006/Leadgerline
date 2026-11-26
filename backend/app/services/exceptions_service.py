"""Exception queue management and trigger-backed audit trail queries."""

from typing import Any, Dict, List, Optional
from uuid import UUID

import psycopg
from fastapi import HTTPException, status

from app.db import set_audit_guc
from app.services.recon_service import get_payment_result_detail, get_settlement_result_detail

EXCEPTION_SORT_COLS = {
    "exposure_paise": "e.exposure_paise",
    "age_days": "e.age_days",
    "review_status": "e.review_status",
    "exception_code": "e.exception_code",
    "created_at": "e.created_at",
}


def list_exceptions(
    conn: psycopg.Connection,
    workspace_id: UUID,
    run_id: Optional[UUID] = None,
    review_status: Optional[str] = None,
    level: Optional[str] = None,
    gateway: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "exposure_paise",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 25,
) -> Dict[str, Any]:
    sort_col = EXCEPTION_SORT_COLS.get(sort_by, "e.exposure_paise")
    order_dir = "ASC" if sort_dir.lower() == "asc" else "DESC"
    offset = (page - 1) * page_size

    where = ["e.workspace_id = %s"]
    params: List[Any] = [workspace_id]
    if run_id:
        where.append("e.run_id = %s")
        params.append(run_id)
    if review_status:
        where.append("e.review_status = %s")
        params.append(review_status)
    if level:
        where.append("e.level = %s")
        params.append(level)
    if gateway:
        where.append("e.gateway = %s")
        params.append(gateway.upper())
    if search:
        where.append("(e.reference_key ILIKE %s OR e.merchant_id ILIKE %s OR e.reason_summary ILIKE %s)")
        pat = f"%{search.strip()}%"
        params.extend([pat, pat, pat])

    where_sql = " AND ".join(where)
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS cnt FROM exceptions e WHERE {where_sql}", params)
        total = cur.fetchone()["cnt"]

        cur.execute(
            f"""
            SELECT e.*, u.email AS resolved_by_email
            FROM exceptions e
            LEFT JOIN users u ON u.id = e.resolved_by
            WHERE {where_sql}
            ORDER BY {sort_col} {order_dir}, e.id ASC
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        )
        items = [dict(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_exception_detail(conn: psycopg.Connection, workspace_id: UUID, exception_id: UUID) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.*, u.email AS resolved_by_email
            FROM exceptions e
            LEFT JOIN users u ON u.id = e.resolved_by
            WHERE e.id = %s AND e.workspace_id = %s
            """,
            (exception_id, workspace_id),
        )
        exc_row = cur.fetchone()
        if exc_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exception not found.")

        cur.execute(
            """
            SELECT id, actor_email, old_status, new_status, action_type, reason, note, created_at
            FROM exception_audit_events
            WHERE exception_id = %s AND workspace_id = %s
            ORDER BY created_at ASC, id ASC
            """,
            (exception_id, workspace_id),
        )
        audit_events = [dict(a) for a in cur.fetchall()]

    if exc_row["level"] == "PAYMENT" and exc_row["payment_result_id"] is not None:
        evidence = get_payment_result_detail(conn, workspace_id, exc_row["payment_result_id"])
    elif exc_row["settlement_result_id"] is not None:
        evidence = get_settlement_result_detail(conn, workspace_id, exc_row["settlement_result_id"])
    else:
        evidence = {}

    return {
        "exception": dict(exc_row),
        "evidence": evidence,
        "audit_events": audit_events,
    }


def update_exception_review(
    conn: psycopg.Connection,
    workspace_id: UUID,
    exception_id: UUID,
    actor_user_id: UUID,
    actor_email: str,
    new_status: str,
    reason: str,
    note: str,
) -> Dict[str, Any]:
    cleaned_reason = reason.strip()
    cleaned_note = note.strip()

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, review_status FROM exceptions
            WHERE id = %s AND workspace_id = %s
            FOR UPDATE
            """,
            (exception_id, workspace_id),
        )
        existing = cur.fetchone()
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exception not found.")

        old_status = existing["review_status"]
        if new_status == "RESOLVED" and not cleaned_reason:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A reason is required to resolve an exception.",
            )
        if old_status == "RESOLVED" and new_status == "OPEN" and not cleaned_reason:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A reason is required to reopen a resolved exception.",
            )

        set_audit_guc(conn, actor_user_id, actor_email, reason=cleaned_reason, note=cleaned_note)

        try:
            cur.execute(
                """
                UPDATE exceptions
                SET review_status = %s,
                    latest_reason = CASE WHEN %s <> '' THEN %s ELSE latest_reason END,
                    latest_note = CASE WHEN %s <> '' THEN %s ELSE latest_note END,
                    resolved_by = CASE WHEN %s = 'RESOLVED' THEN %s WHEN %s = 'OPEN' THEN NULL ELSE resolved_by END,
                    resolved_at = CASE WHEN %s = 'RESOLVED' THEN NOW() WHEN %s = 'OPEN' THEN NULL ELSE resolved_at END,
                    updated_at = NOW()
                WHERE id = %s AND workspace_id = %s
                """,
                (
                    new_status,
                    cleaned_reason,
                    cleaned_reason,
                    cleaned_note,
                    cleaned_note,
                    new_status,
                    actor_user_id,
                    new_status,
                    new_status,
                    new_status,
                    exception_id,
                    workspace_id,
                ),
            )
            # If status didn't change but note was added, write explicit NOTE_UPDATED audit event
            if old_status == new_status and cleaned_note:
                cur.execute(
                    """
                    INSERT INTO exception_audit_events (
                        workspace_id, exception_id, run_id, actor_user_id, actor_email,
                        old_status, new_status, action_type, reason, note
                    )
                    SELECT workspace_id, id, run_id, %s, %s, review_status, review_status,
                           'NOTE_UPDATED', COALESCE(NULLIF(%s, ''), 'Analyst note added'), %s
                    FROM exceptions WHERE id = %s
                    """,
                    (actor_user_id, actor_email, cleaned_reason, cleaned_note, exception_id),
                )
        except psycopg.Error as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc).split("\n")[0])

    return get_exception_detail(conn, workspace_id, exception_id)
