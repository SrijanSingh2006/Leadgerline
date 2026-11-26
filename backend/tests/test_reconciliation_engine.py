"""End-to-end PostgreSQL Level A & Level B reconciliation correctness, late arrival, and scheduled CLI tests."""

import os
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient

from app.jobs.reconcile_job import run_for_workspace
from tests.conftest import register_and_get_csrf


def test_demo_reconciliation_all_scenarios_and_late_arrival(client: TestClient) -> None:
    user = register_and_get_csrf(client, "recon@example.com")
    csrf = user["csrf_token"]
    ws_id = UUID(user["workspace_id"])

    # Load synthetic demo data
    load_resp = client.post("/api/imports/load-demo", headers={"X-CSRF-Token": csrf})
    assert load_resp.status_code == 200

    # Run #1 As-Of 2026-11-12
    run1 = client.post(
        "/api/runs",
        json={"as_of_date": "2026-11-12"},
        headers={"X-CSRF-Token": csrf},
    )
    assert run1.status_code == 200, run1.text
    r1 = run1.json()
    run1_id = r1["id"]

    # Fetch all payment results
    payments = client.get(f"/api/recon/payments?run_id={run1_id}&page_size=100").json()["items"]
    by_ref = {p["payment_reference_display"]: p for p in payments}

    # Hero ₹5 shortfall constituent payments matched cleanly at Level A
    assert by_ref["RZP-PAY-1001"]["primary_status"] == "MATCHED"
    assert by_ref["RZP-PAY-1002"]["primary_status"] == "MATCHED"

    # Fee leakage case: Cashfree CARD 250 bps vs 200 bps rule -> ₹12.50 (1250 paise) overcharge
    assert by_ref["CF-PAY-2001"]["primary_status"] == "FEE_VARIANCE"
    assert by_ref["CF-PAY-2001"]["expected_fee_paise"] == 5000
    assert by_ref["CF-PAY-2001"]["actual_fee_paise"] == 6250
    assert by_ref["CF-PAY-2001"]["fee_variance_paise"] == 1250

    # Refund mismatch, amount mismatch, amount-match trap, ambiguous duplicate
    assert by_ref["RZP-PAY-2002"]["primary_status"] == "REFUND_MISMATCH"
    assert by_ref["PAYU-PAY-2003"]["primary_status"] == "AMOUNT_MISMATCH"
    assert by_ref["RZP-PAY-3001"]["primary_status"] == "MISSING_IN_GATEWAY"
    assert by_ref["RZP-PAY-3002"]["primary_status"] == "MISSING_IN_LEDGER"
    assert by_ref["PAYU-DUP-4001"]["primary_status"] == "AMBIGUOUS_DUPLICATE"
    assert by_ref["PAYU-DUP-4001"]["ledger_count"] == 2
    assert by_ref["PAYU-DUP-4001"]["gateway_count"] == 1
    assert len(by_ref["PAYU-DUP-4001"]["candidate_rows"]["ledger"]) == 2

    # Fetch all settlement results
    settlements = client.get(f"/api/recon/settlements?run_id={run1_id}&page_size=100").json()["items"]
    by_batch = {s["settlement_batch_display"]: s for s in settlements}

    # Verify exact Hero ₹5 Shortfall Case
    hero = by_batch["BATCH-RZP-20261110-01"]
    assert hero["payment_count"] == 2
    assert hero["gw_gross_paise"] == 100000
    assert hero["gw_fee_paise"] == 2000
    assert hero["gw_refund_paise"] == 10000
    assert hero["expected_bank_credit_paise"] == 88000
    assert hero["actual_bank_deposit_paise"] == 87500
    assert hero["bank_variance_paise"] == -500
    assert hero["primary_status"] == "SHORT_SETTLEMENT"
    assert "SHORT_CREDIT" in hero["reason_flags"]

    # Bank-ref mapped batch & holiday calendar batch & signed adjustment batch all MATCHED
    assert by_batch["BATCH-RZP-20261110-02"]["primary_status"] == "MATCHED"
    assert "MAPPED_FROM_BANK_REF" in by_batch["BATCH-RZP-20261110-02"]["reason_flags"]
    assert by_batch["BATCH-CF-20261106-01"]["primary_status"] == "MATCHED"
    assert by_batch["BATCH-CF-20261106-01"]["settlement_due_date"] == "2026-11-10"
    assert by_batch["BATCH-RZP-20261110-04"]["primary_status"] == "MATCHED"
    assert by_batch["BATCH-RZP-20261110-04"]["gw_adjustment_paise"] == -25000

    # Zero double-counting: fee leakage batch settles cleanly at reported net ₹2,437.50
    assert by_batch["BATCH-CF-20261110-02"]["primary_status"] == "MATCHED"
    assert by_batch["BATCH-CF-20261110-02"]["bank_variance_paise"] == 0
    assert "FEE_VARIANCE_IN_BATCH" in by_batch["BATCH-CF-20261110-02"]["reason_flags"]

    # Duplicate deposit, bank-only, missing in bank, over settlement, ambiguous batch, late+short, pending
    assert by_batch["BATCH-CF-20261110-03"]["primary_status"] == "DUPLICATE_DEPOSIT"
    assert by_batch["BATCH-UNKNOWN-99"]["primary_status"] == "BANK_ONLY_CREDIT"
    assert by_batch["BATCH-RZP-20261109-99"]["primary_status"] == "MISSING_IN_BANK"
    assert by_batch["BATCH-CF-20261110-08"]["primary_status"] == "OVER_SETTLEMENT"
    assert by_batch["BATCH-PAYU-20261110-02"]["primary_status"] == "AMBIGUOUS_BATCH"
    assert "DEPENDS_ON_AMBIGUOUS_PAYMENT" in by_batch["BATCH-PAYU-20261110-02"]["reason_flags"]
    assert by_batch["BATCH-PAYU-20261109-LS"]["primary_status"] == "SHORT_SETTLEMENT"
    assert set(["LATE_DEPOSIT", "SHORT_CREDIT"]).issubset(set(by_batch["BATCH-PAYU-20261109-LS"]["reason_flags"]))
    assert by_batch["BATCH-RZP-20261111-LATE"]["primary_status"] == "PENDING"

    # Now upload late bank statement CSV and execute Run #2 As-Of 2026-11-16
    late_csv = client.get("/api/imports/demo-late-statement").content
    prev_late = client.post(
        "/api/imports/preview",
        data={"source_type": "bank_statements"},
        files={"file": ("late.csv", late_csv, "text/csv")},
        headers={"X-CSRF-Token": csrf},
    ).json()
    assert prev_late["accepted_rows"] == 1
    assert (
        client.post(
            f"/api/imports/{prev_late['import_batch_id']}/confirm",
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )

    run2 = client.post(
        "/api/runs",
        json={"as_of_date": "2026-11-16"},
        headers={"X-CSRF-Token": csrf},
    ).json()
    run2_id = run2["id"]

    # Run #1 MUST still show PENDING (historical snapshot preserved!)
    s_run1 = client.get(f"/api/recon/settlements?run_id={run1_id}&search=BATCH-RZP-20261111-LATE").json()["items"]
    assert s_run1[0]["primary_status"] == "PENDING"

    # Run #2 MUST show MATCHED_LATE with LATE_DEPOSIT flag
    s_run2 = client.get(f"/api/recon/settlements?run_id={run2_id}&search=BATCH-RZP-20261111-LATE").json()["items"]
    assert s_run2[0]["primary_status"] == "MATCHED_LATE"
    assert "LATE_DEPOSIT" in s_run2[0]["reason_flags"]

    # Scheduled CLI job executes cleanly via the same stored procedure
    sched_run = run_for_workspace(ws_id, run_mode="SCHEDULED")
    assert sched_run["status"] == "COMPLETED"
    assert sched_run["run_mode"] == "SCHEDULED"


def test_concurrent_running_guard_prevents_conflicting_run(client: TestClient) -> None:
    user = register_and_get_csrf(client, "lock@example.com")
    csrf = user["csrf_token"]
    ws_id = user["workspace_id"]
    client.post("/api/imports/load-demo", headers={"X-CSRF-Token": csrf})
    rv_id = client.get("/api/rules").json()[0]["id"]

    # Insert an active RUNNING row under migration connection to simulate an active job
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"], autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO reconciliation_runs (
                    workspace_id, rule_version_id, run_mode, status, as_of_date, cutoff_ts, triggered_by
                ) VALUES (%s, %s, 'MANUAL', 'RUNNING', '2026-11-12', NOW(), %s)
                """,
                (ws_id, rv_id, user["id"]),
            )

    conflict = client.post(
        "/api/runs",
        json={"as_of_date": "2026-11-12"},
        headers={"X-CSRF-Token": csrf},
    )
    assert conflict.status_code == 409
    assert "CONCURRENT_RUN_ACTIVE" in conflict.json()["detail"]
