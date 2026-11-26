"""Reconciliation execution service (calls PL/pgSQL run_reconciliation) and analytical queries."""

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from fastapi import HTTPException, status

from app.db import get_db_conn, set_audit_guc

IST = ZoneInfo("Asia/Kolkata")

PAYMENT_SORT_COLS = {
    "payment_date": "rpr.payment_date",
    "gateway": "rpr.gateway",
    "merchant_id": "rpr.merchant_id",
    "primary_status": "rpr.primary_status",
    "ledger_gross_paise": "rpr.ledger_gross_paise",
    "fee_variance_paise": "rpr.fee_variance_paise",
    "amount_variance_paise": "rpr.amount_variance_paise",
}

SETTLEMENT_SORT_COLS = {
    "batch_payment_date": "rsr.batch_payment_date",
    "settlement_due_date": "rsr.settlement_due_date",
    "gateway": "rsr.gateway",
    "primary_status": "rsr.primary_status",
    "expected_bank_credit_paise": "rsr.expected_bank_credit_paise",
    "actual_bank_deposit_paise": "rsr.actual_bank_deposit_paise",
    "bank_variance_paise": "rsr.bank_variance_paise",
}


def _resolve_rule_version_id(cur: psycopg.Cursor, workspace_id: UUID, rule_version_id: Optional[UUID]) -> UUID:
    if rule_version_id is not None:
        cur.execute(
            "SELECT id FROM rule_versions WHERE id = %s AND workspace_id = %s",
            (rule_version_id, workspace_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule version not found in workspace.")
        return row["id"]

    cur.execute(
        "SELECT id FROM rule_versions WHERE workspace_id = %s AND is_active = TRUE LIMIT 1",
        (workspace_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active rule version found.")
    return row["id"]


def _record_failed_run(
    workspace_id: UUID,
    rule_version_id: UUID,
    as_of_date: date,
    cutoff_ts: datetime,
    triggered_by: UUID,
    run_mode: str,
    error_message: str,
) -> UUID:
    with get_db_conn() as err_conn:
        with err_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO reconciliation_runs (
                    workspace_id, rule_version_id, run_mode, status,
                    as_of_date, cutoff_ts, triggered_by, started_at, completed_at, duration_ms, error_message
                ) VALUES (%s, %s, %s, 'FAILED', %s, %s, %s, NOW(), NOW(), 1, %s)
                RETURNING id
                """,
                (workspace_id, rule_version_id, run_mode, as_of_date, cutoff_ts, triggered_by, error_message[:500]),
            )
            return cur.fetchone()["id"]


def execute_reconciliation_run(
    workspace_id: UUID,
    triggered_by: UUID,
    actor_email: str,
    as_of_date: Optional[date] = None,
    cutoff_ts: Optional[datetime] = None,
    rule_version_id: Optional[UUID] = None,
    snapshot_max_import_id: Optional[int] = None,
    run_mode: str = "MANUAL",
) -> Dict[str, Any]:
    effective_cutoff = cutoff_ts or datetime.now(timezone.utc)
    if effective_cutoff.tzinfo is None:
        effective_cutoff = effective_cutoff.replace(tzinfo=IST)
    effective_as_of = as_of_date or effective_cutoff.astimezone(IST).date()

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            resolved_rv_id = _resolve_rule_version_id(cur, workspace_id, rule_version_id)

    try:
        with get_db_conn() as conn:
            set_audit_guc(conn, triggered_by, actor_email, reason=f"Detected in {run_mode} reconciliation run")
            with conn.cursor() as cur:
                cur.execute(
                    "CALL run_reconciliation(%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        workspace_id,
                        resolved_rv_id,
                        effective_as_of,
                        effective_cutoff,
                        triggered_by,
                        run_mode,
                        snapshot_max_import_id,
                        None,
                    ),
                )
                out_row = cur.fetchone()
                run_id = out_row["p_run_id"]
                return get_run_by_id(conn, workspace_id, run_id)
    except psycopg.Error as exc:
        msg = str(exc).split("\n")[0]
        sqlstate = getattr(exc, "sqlstate", "") or ""
        if "CONCURRENT_RUN_ACTIVE" in msg or sqlstate == "P0003":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        if sqlstate.startswith("P00"):
            _record_failed_run(
                workspace_id, resolved_rv_id, effective_as_of, effective_cutoff, triggered_by, run_mode, msg
            )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
        err_msg = f"Reconciliation failed: {exc.__class__.__name__}"
        _record_failed_run(
            workspace_id, resolved_rv_id, effective_as_of, effective_cutoff, triggered_by, run_mode, err_msg
        )
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=err_msg)
    except HTTPException:
        raise
    except Exception as exc:
        msg = f"Reconciliation failed: {exc.__class__.__name__}"
        _record_failed_run(
            workspace_id, resolved_rv_id, effective_as_of, effective_cutoff, triggered_by, run_mode, msg
        )
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=msg)


def get_run_by_id(conn: psycopg.Connection, workspace_id: UUID, run_id: UUID) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rr.*, rv.version_number AS rule_version_number, rv.name AS rule_version_name,
                   u.email AS triggered_by_email
            FROM reconciliation_runs rr
            JOIN rule_versions rv ON rv.id = rr.rule_version_id
            JOIN users u ON u.id = rr.triggered_by
            WHERE rr.id = %s AND rr.workspace_id = %s
            """,
            (run_id, workspace_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reconciliation run not found.")
        return dict(row)


def list_runs(conn: psycopg.Connection, workspace_id: UUID) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rr.*, rv.version_number AS rule_version_number, rv.name AS rule_version_name,
                   u.email AS triggered_by_email
            FROM reconciliation_runs rr
            JOIN rule_versions rv ON rv.id = rr.rule_version_id
            JOIN users u ON u.id = rr.triggered_by
            WHERE rr.workspace_id = %s
            ORDER BY rr.started_at DESC
            LIMIT 100
            """,
            (workspace_id,),
        )
        return [dict(r) for r in cur.fetchall()]


def get_dashboard_summary(
    conn: psycopg.Connection,
    workspace_id: UUID,
    run_id: Optional[UUID] = None,
) -> Dict[str, Any]:
    runs = list_runs(conn, workspace_id)
    completed_runs = [r for r in runs if r["status"] == "COMPLETED"]

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM payments_ledger WHERE workspace_id = %s) AS payments_ledger,
                (SELECT COUNT(*) FROM gateway_settlements WHERE workspace_id = %s) AS gateway_settlements,
                (SELECT COUNT(*) FROM bank_statements WHERE workspace_id = %s) AS bank_statements
            """,
            (workspace_id, workspace_id, workspace_id),
        )
        feed_counts = dict(cur.fetchone())

    selected_run = None
    if run_id is not None:
        selected_run = next((r for r in runs if str(r["id"]) == str(run_id)), None)
        if selected_run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found in workspace.")
    elif completed_runs:
        selected_run = completed_runs[0]

    if selected_run is None or selected_run["status"] != "COMPLETED":
        return {
            "run": selected_run,
            "available_runs": runs,
            "trend": [],
            "gateway_breakdown": [],
            "exception_breakdown": [],
            "feed_counts": feed_counts,
        }

    target_run_id = selected_run["id"]
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT payment_date, gateway, total_payments, matched_payments,
                   ledger_gross_paise, gw_gross_paise, expected_fee_paise,
                   actual_fee_paise, net_fee_variance_paise
            FROM vw_daily_gateway_reconciliation
            WHERE workspace_id = %s AND run_id = %s
            ORDER BY payment_date ASC, gateway ASC
            """,
            (workspace_id, target_run_id),
        )
        trend = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            WITH pay AS (
                SELECT gateway, COUNT(*) AS payment_total,
                       COUNT(*) FILTER (WHERE primary_status = 'MATCHED') AS payment_matched
                FROM reconciliation_payment_results
                WHERE workspace_id = %s AND run_id = %s
                GROUP BY gateway
            ),
            stl AS (
                SELECT gateway,
                       COUNT(*) AS settlement_total,
                       COUNT(*) FILTER (WHERE primary_status IN ('MATCHED', 'MATCHED_LATE')) AS settlement_matched,
                       COALESCE(SUM(expected_bank_credit_paise), 0) AS expected_bank_credit_paise,
                       COALESCE(SUM(actual_bank_deposit_paise), 0) AS actual_bank_deposit_paise,
                       COALESCE(SUM(bank_variance_paise) FILTER (WHERE primary_status <> 'PENDING'), 0) AS bank_variance_paise
                FROM reconciliation_settlement_results
                WHERE workspace_id = %s AND run_id = %s
                GROUP BY gateway
            )
            SELECT
                COALESCE(pay.gateway, stl.gateway) AS gateway,
                COALESCE(pay.payment_total, 0) AS payment_total,
                COALESCE(pay.payment_matched, 0) AS payment_matched,
                COALESCE(stl.settlement_total, 0) AS settlement_total,
                COALESCE(stl.settlement_matched, 0) AS settlement_matched,
                COALESCE(stl.expected_bank_credit_paise, 0) AS expected_bank_credit_paise,
                COALESCE(stl.actual_bank_deposit_paise, 0) AS actual_bank_deposit_paise,
                COALESCE(stl.bank_variance_paise, 0) AS bank_variance_paise
            FROM pay
            FULL OUTER JOIN stl ON pay.gateway = stl.gateway
            ORDER BY gateway ASC
            """,
            (workspace_id, target_run_id, workspace_id, target_run_id),
        )
        gateway_breakdown = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT level, exception_code, COUNT(*) AS item_count,
                   COALESCE(SUM(exposure_paise), 0) AS exposure_paise
            FROM exceptions
            WHERE workspace_id = %s AND run_id = %s
            GROUP BY level, exception_code
            ORDER BY exposure_paise DESC, item_count DESC
            """,
            (workspace_id, target_run_id),
        )
        exception_breakdown = [dict(r) for r in cur.fetchall()]

    return {
        "run": selected_run,
        "available_runs": runs,
        "trend": trend,
        "gateway_breakdown": gateway_breakdown,
        "exception_breakdown": exception_breakdown,
        "feed_counts": feed_counts,
    }


def list_payment_results(
    conn: psycopg.Connection,
    workspace_id: UUID,
    run_id: UUID,
    status_filter: Optional[str] = None,
    gateway: Optional[str] = None,
    channel: Optional[str] = None,
    batch_ref: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "payment_date",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 25,
) -> Dict[str, Any]:
    get_run_by_id(conn, workspace_id, run_id)
    sort_col = PAYMENT_SORT_COLS.get(sort_by, "rpr.payment_date")
    order_dir = "ASC" if sort_dir.lower() == "asc" else "DESC"
    offset = (page - 1) * page_size

    where = ["rpr.workspace_id = %s", "rpr.run_id = %s"]
    params: List[Any] = [workspace_id, run_id]
    if status_filter:
        where.append("rpr.primary_status = %s")
        params.append(status_filter)
    if gateway:
        where.append("rpr.gateway = %s")
        params.append(gateway.upper())
    if channel:
        where.append("rpr.payment_channel = %s")
        params.append(channel.upper())
    if batch_ref:
        where.append("rpr.norm_batch_ref = fn_normalize_batch_ref(%s, '')")
        params.append(batch_ref)
    if search:
        where.append("(rpr.payment_reference_display ILIKE %s OR rpr.merchant_id ILIKE %s OR COALESCE(rpr.settlement_batch_id, '') ILIKE %s)")
        pat = f"%{search.strip()}%"
        params.extend([pat, pat, pat])

    where_sql = " AND ".join(where)
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS cnt FROM reconciliation_payment_results rpr WHERE {where_sql}", params)
        total = cur.fetchone()["cnt"]

        cur.execute(
            f"""
            SELECT rpr.*
            FROM reconciliation_payment_results rpr
            WHERE {where_sql}
            ORDER BY {sort_col} {order_dir}, rpr.id ASC
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        )
        items = [dict(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_payment_result_detail(conn: psycopg.Connection, workspace_id: UUID, result_id: int) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rpr.*, rr.rule_version_id, rv.version_number AS rule_version_number, rv.name AS rule_version_name,
                   re.fee_bps AS rule_fee_bps, re.fixed_fee_paise AS rule_fixed_fee_paise,
                   re.amount_tolerance_paise AS rule_amount_tol_paise, re.fee_tolerance_paise AS rule_fee_tol_paise,
                   re.merchant_id AS rule_merchant_pattern, re.gateway AS rule_gateway_pattern, re.payment_channel AS rule_channel_pattern
            FROM reconciliation_payment_results rpr
            JOIN reconciliation_runs rr ON rr.id = rpr.run_id
            JOIN rule_versions rv ON rv.id = rr.rule_version_id
            LEFT JOIN rule_entries re ON re.id = rpr.rule_entry_id
            WHERE rpr.id = %s AND rpr.workspace_id = %s
            """,
            (result_id, workspace_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment reconciliation record not found.")

        settlement_row = None
        if row["norm_batch_ref"]:
            cur.execute(
                """
                SELECT * FROM reconciliation_settlement_results
                WHERE run_id = %s AND workspace_id = %s AND merchant_id = %s AND gateway = %s AND norm_batch_ref = %s
                LIMIT 1
                """,
                (row["run_id"], workspace_id, row["merchant_id"], row["gateway"], row["norm_batch_ref"]),
            )
            s = cur.fetchone()
            settlement_row = dict(s) if s else None

        return {"payment": dict(row), "linked_settlement": settlement_row}


def list_settlement_results(
    conn: psycopg.Connection,
    workspace_id: UUID,
    run_id: UUID,
    status_filter: Optional[str] = None,
    gateway: Optional[str] = None,
    flag_filter: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "batch_payment_date",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 25,
) -> Dict[str, Any]:
    get_run_by_id(conn, workspace_id, run_id)
    sort_col = SETTLEMENT_SORT_COLS.get(sort_by, "rsr.batch_payment_date")
    order_dir = "ASC" if sort_dir.lower() == "asc" else "DESC"
    offset = (page - 1) * page_size

    where = ["rsr.workspace_id = %s", "rsr.run_id = %s"]
    params: List[Any] = [workspace_id, run_id]
    if status_filter:
        where.append("rsr.primary_status = %s")
        params.append(status_filter)
    if gateway:
        where.append("rsr.gateway = %s")
        params.append(gateway.upper())
    if flag_filter:
        where.append("rsr.reason_flags @> %s::jsonb")
        params.append(f'["{flag_filter}"]')
    if search:
        where.append("(rsr.settlement_batch_display ILIKE %s OR rsr.merchant_id ILIKE %s OR rsr.norm_batch_ref ILIKE %s)")
        pat = f"%{search.strip()}%"
        params.extend([pat, pat, pat])

    where_sql = " AND ".join(where)
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS cnt FROM reconciliation_settlement_results rsr WHERE {where_sql}", params)
        total = cur.fetchone()["cnt"]

        cur.execute(
            f"""
            SELECT rsr.*
            FROM reconciliation_settlement_results rsr
            WHERE {where_sql}
            ORDER BY {sort_col} {order_dir} NULLS LAST, rsr.id ASC
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        )
        items = [dict(r) for r in cur.fetchall()]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_settlement_result_detail(conn: psycopg.Connection, workspace_id: UUID, result_id: int) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rsr.*, rr.as_of_date, rr.cutoff_ts, rr.rule_version_id,
                   rv.version_number AS rule_version_number, rv.name AS rule_version_name
            FROM reconciliation_settlement_results rsr
            JOIN reconciliation_runs rr ON rr.id = rsr.run_id
            JOIN rule_versions rv ON rv.id = rr.rule_version_id
            WHERE rsr.id = %s AND rsr.workspace_id = %s
            """,
            (result_id, workspace_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settlement reconciliation record not found.")

        # Fetch constituent payment results for this batch
        cur.execute(
            """
            SELECT *
            FROM reconciliation_payment_results
            WHERE run_id = %s AND workspace_id = %s
              AND merchant_id = %s AND gateway = %s AND norm_batch_ref = %s
            ORDER BY payment_date ASC, id ASC
            """,
            (row["run_id"], workspace_id, row["merchant_id"], row["gateway"], row["norm_batch_ref"]),
        )
        payments = [dict(p) for p in cur.fetchall()]

        # Also fetch raw gateway settlement rows in snapshot for audit trace
        cur.execute(
            """
            SELECT gs.*
            FROM gateway_settlements gs
            JOIN import_batches ib ON ib.id = gs.import_batch_id
            WHERE gs.workspace_id = %s
              AND gs.merchant_id = %s AND gs.gateway = %s AND gs.norm_batch_ref = %s
              AND ib.status = 'COMMITTED'
            ORDER BY gs.id ASC
            """,
            (workspace_id, row["merchant_id"], row["gateway"], row["norm_batch_ref"]),
        )
        gw_rows = [dict(g) for g in cur.fetchall()]

        return {
            "settlement": dict(row),
            "constituent_payments": payments,
            "gateway_source_rows": gw_rows,
        }
