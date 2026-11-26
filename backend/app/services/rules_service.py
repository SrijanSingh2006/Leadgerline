"""Versioned business rules management and non-mutating Rule Replay simulation."""

from typing import Any, Dict, List
from uuid import UUID

import psycopg
from fastapi import HTTPException, status

from app.db import get_pool, set_audit_guc
from app.schemas.rules import RuleEntryIn


def list_rule_versions(conn: psycopg.Connection, workspace_id: UUID) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rv.*, u.email AS created_by_email
            FROM rule_versions rv
            JOIN users u ON u.id = rv.created_by
            WHERE rv.workspace_id = %s
            ORDER BY rv.version_number DESC
            """,
            (workspace_id,),
        )
        versions = [dict(v) for v in cur.fetchall()]
        for v in versions:
            cur.execute(
                """
                SELECT * FROM rule_entries
                WHERE rule_version_id = %s
                ORDER BY
                    (CASE WHEN merchant_id <> '*' THEN 4 ELSE 0 END) +
                    (CASE WHEN gateway <> '*' THEN 2 ELSE 0 END) +
                    (CASE WHEN payment_channel <> '*' THEN 1 ELSE 0 END) DESC,
                    priority ASC
                """,
                (v["id"],),
            )
            v["entries"] = [dict(e) for e in cur.fetchall()]
        return versions


def create_rule_version(
    conn: psycopg.Connection,
    workspace_id: UUID,
    user_id: UUID,
    name: str,
    description: str,
    activate: bool,
    entries: List[RuleEntryIn],
) -> Dict[str, Any]:
    seen_keys = set()
    for e in entries:
        key = (e.merchant_id.strip().upper(), e.gateway.strip().upper(), e.payment_channel.strip().upper())
        if key in seen_keys:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Duplicate rule scope tuple in draft: {key}",
            )
        seen_keys.add(key)

    with conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(MAX(version_number), 0) + 1 AS next_ver FROM rule_versions WHERE workspace_id = %s",
            (workspace_id,),
        )
        next_ver = cur.fetchone()["next_ver"]

        if activate:
            cur.execute("UPDATE rule_versions SET is_active = FALSE WHERE workspace_id = %s AND is_active = TRUE", (workspace_id,))

        cur.execute(
            """
            INSERT INTO rule_versions (workspace_id, version_number, name, description, is_active, created_by)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (workspace_id, next_ver, name.strip(), description.strip(), activate, user_id),
        )
        rv_id = cur.fetchone()["id"]

        for e in entries:
            cur.execute(
                """
                INSERT INTO rule_entries (
                    rule_version_id, merchant_id, gateway, payment_channel,
                    fee_bps, fixed_fee_paise, amount_tolerance_paise, fee_tolerance_paise,
                    settlement_window_days, priority, notes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    rv_id,
                    e.merchant_id.strip().upper(),
                    e.gateway.strip().upper(),
                    e.payment_channel.strip().upper(),
                    e.fee_bps,
                    e.fixed_fee_paise,
                    e.amount_tolerance_paise,
                    e.fee_tolerance_paise,
                    e.settlement_window_days,
                    e.priority,
                    e.notes.strip(),
                ),
            )

    versions = list_rule_versions(conn, workspace_id)
    return next(v for v in versions if v["id"] == rv_id)


def replay_rule_draft(
    workspace_id: UUID,
    user_id: UUID,
    actor_email: str,
    baseline_run_id: UUID,
    draft_entries: List[RuleEntryIn],
) -> Dict[str, Any]:
    """Simulate draft rules against a fixed baseline run snapshot and cutoff WITHOUT mutating official state.

    Executes the exact production `run_reconciliation` stored procedure inside an isolated transaction
    that is explicitly rolled back after extracting comparison deltas and sample affected records.
    """
    seen_keys = set()
    for e in draft_entries:
        key = (e.merchant_id.strip().upper(), e.gateway.strip().upper(), e.payment_channel.strip().upper())
        if key in seen_keys:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Duplicate rule scope tuple in draft: {key}",
            )
        seen_keys.add(key)

    pool = get_pool()
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, rule_version_id, as_of_date, cutoff_ts, snapshot_max_import_id, summary_metrics, status
                    FROM reconciliation_runs
                    WHERE id = %s AND workspace_id = %s
                    """,
                    (baseline_run_id, workspace_id),
                )
                baseline = cur.fetchone()
                if baseline is None or baseline["status"] != "COMPLETED":
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Baseline completed reconciliation run not found.",
                    )

                # Create temporary draft rule version (will be rolled back!)
                cur.execute(
                    "SELECT COALESCE(MAX(version_number), 0) + 1 AS next_ver FROM rule_versions WHERE workspace_id = %s",
                    (workspace_id,),
                )
                temp_ver = cur.fetchone()["next_ver"]
                cur.execute(
                    """
                    INSERT INTO rule_versions (workspace_id, version_number, name, description, is_active, created_by)
                    VALUES (%s, %s, '__REPLAY_DRAFT__', 'Non-persisted rule replay simulation', FALSE, %s)
                    RETURNING id
                    """,
                    (workspace_id, temp_ver, user_id),
                )
                draft_rv_id = cur.fetchone()["id"]

                for e in draft_entries:
                    cur.execute(
                        """
                        INSERT INTO rule_entries (
                            rule_version_id, merchant_id, gateway, payment_channel,
                            fee_bps, fixed_fee_paise, amount_tolerance_paise, fee_tolerance_paise,
                            settlement_window_days, priority, notes
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            draft_rv_id,
                            e.merchant_id.strip().upper(),
                            e.gateway.strip().upper(),
                            e.payment_channel.strip().upper(),
                            e.fee_bps,
                            e.fixed_fee_paise,
                            e.amount_tolerance_paise,
                            e.fee_tolerance_paise,
                            e.settlement_window_days,
                            e.priority,
                            e.notes.strip(),
                        ),
                    )

                set_audit_guc(conn, user_id, actor_email, reason="Rule Replay simulation")
                cur.execute(
                    "CALL run_reconciliation(%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        workspace_id,
                        draft_rv_id,
                        baseline["as_of_date"],
                        baseline["cutoff_ts"],
                        user_id,
                        "MANUAL",
                        baseline["snapshot_max_import_id"],
                        None,
                    ),
                )
                replay_run_id = cur.fetchone()["p_run_id"]

                cur.execute("SELECT summary_metrics FROM reconciliation_runs WHERE id = %s", (replay_run_id,))
                replay_summary = cur.fetchone()["summary_metrics"]

                # Compute payment status transitions
                cur.execute(
                    """
                    SELECT
                        b.primary_status AS from_status,
                        r.primary_status AS to_status,
                        COUNT(*) AS record_count,
                        COALESCE(SUM(r.expected_fee_paise - b.expected_fee_paise), 0) AS expected_fee_delta_paise
                    FROM reconciliation_payment_results b
                    JOIN reconciliation_payment_results r
                      ON r.merchant_id = b.merchant_id
                     AND r.gateway = b.gateway
                     AND r.norm_payment_ref = b.norm_payment_ref
                    WHERE b.run_id = %s AND r.run_id = %s
                      AND (b.primary_status <> r.primary_status OR b.expected_fee_paise <> r.expected_fee_paise)
                    GROUP BY b.primary_status, r.primary_status
                    ORDER BY record_count DESC
                    """,
                    (baseline_run_id, replay_run_id),
                )
                transitions = [dict(t) for t in cur.fetchall()]

                # Sample affected records with source evidence
                cur.execute(
                    """
                    SELECT
                        'PAYMENT' AS level,
                        b.merchant_id,
                        b.gateway,
                        b.payment_reference_display AS reference,
                        b.payment_channel,
                        b.ledger_gross_paise,
                        b.actual_fee_paise,
                        b.primary_status AS baseline_status,
                        r.primary_status AS replay_status,
                        b.expected_fee_paise AS baseline_expected_fee_paise,
                        r.expected_fee_paise AS replay_expected_fee_paise,
                        b.fee_variance_paise AS baseline_variance_paise,
                        r.fee_variance_paise AS replay_variance_paise
                    FROM reconciliation_payment_results b
                    JOIN reconciliation_payment_results r
                      ON r.merchant_id = b.merchant_id
                     AND r.gateway = b.gateway
                     AND r.norm_payment_ref = b.norm_payment_ref
                    WHERE b.run_id = %s AND r.run_id = %s
                      AND (b.primary_status <> r.primary_status OR b.expected_fee_paise <> r.expected_fee_paise)
                    ORDER BY ABS(r.fee_variance_paise - b.fee_variance_paise) DESC, b.id ASC
                    LIMIT 25
                    """,
                    (baseline_run_id, replay_run_id),
                )
                sample_cases = [dict(c) for c in cur.fetchall()]

                # Also check settlement status shifts (e.g., settlement window days changed PENDING <-> MISSING_IN_BANK or MATCHED <-> MATCHED_LATE)
                cur.execute(
                    """
                    SELECT
                        'SETTLEMENT' AS level,
                        b.merchant_id,
                        b.gateway,
                        b.settlement_batch_display AS reference,
                        'BATCH' AS payment_channel,
                        b.expected_bank_credit_paise AS ledger_gross_paise,
                        b.actual_bank_deposit_paise AS actual_fee_paise,
                        b.primary_status AS baseline_status,
                        r.primary_status AS replay_status,
                        0::BIGINT AS baseline_expected_fee_paise,
                        0::BIGINT AS replay_expected_fee_paise,
                        b.bank_variance_paise AS baseline_variance_paise,
                        r.bank_variance_paise AS replay_variance_paise
                    FROM reconciliation_settlement_results b
                    JOIN reconciliation_settlement_results r
                      ON r.merchant_id = b.merchant_id
                     AND r.gateway = b.gateway
                     AND r.norm_batch_ref = b.norm_batch_ref
                    WHERE b.run_id = %s AND r.run_id = %s
                      AND b.primary_status <> r.primary_status
                    ORDER BY b.id ASC
                    LIMIT 25
                    """,
                    (baseline_run_id, replay_run_id),
                )
                sample_cases.extend(dict(c) for c in cur.fetchall())

            base_sum = baseline["summary_metrics"]
            deltas = {
                "payment_matched_delta": int(replay_summary.get("payment_matched", 0)) - int(base_sum.get("payment_matched", 0)),
                "payment_exceptions_delta": int(replay_summary.get("payment_exceptions", 0)) - int(base_sum.get("payment_exceptions", 0)),
                "settlement_matched_delta": int(replay_summary.get("settlement_matched", 0)) - int(base_sum.get("settlement_matched", 0)),
                "settlement_pending_delta": int(replay_summary.get("settlement_pending", 0)) - int(base_sum.get("settlement_pending", 0)),
                "expected_fee_delta_paise": int(replay_summary.get("expected_fee_paise", 0)) - int(base_sum.get("expected_fee_paise", 0)),
                "fee_variance_delta_paise": int(replay_summary.get("fee_variance_paise", 0)) - int(base_sum.get("fee_variance_paise", 0)),
                "total_exposure_delta_paise": int(replay_summary.get("total_exception_exposure_paise", 0)) - int(base_sum.get("total_exception_exposure_paise", 0)),
            }

            return {
                "baseline_run_id": baseline_run_id,
                "baseline_rule_version_id": baseline["rule_version_id"],
                "as_of_date": baseline["as_of_date"].isoformat(),
                "cutoff_ts": baseline["cutoff_ts"].isoformat(),
                "snapshot_max_import_id": baseline["snapshot_max_import_id"],
                "baseline_summary": base_sum,
                "replay_summary": replay_summary,
                "deltas": deltas,
                "status_transitions": transitions,
                "sample_affected_cases": sample_cases[:30],
                "mutated_official_state": False,
            }
        finally:
            # ALWAYS roll back so active rules, runs, and official results remain 100% unchanged!
            conn.rollback()
