"""CSV import validation, quarantine, idempotency, conflict detection, and business duplicate preservation tests."""

from fastapi.testclient import TestClient

from tests.conftest import register_and_get_csrf


def test_import_validation_quarantine_idempotency_and_conflicts(client: TestClient) -> None:
    user = register_and_get_csrf(client, "imports@example.com")
    csrf = user["csrf_token"]

    # 1. Templates download cleanly
    for src in ("payments_ledger", "gateway_settlements", "bank_statements"):
        r = client.get(f"/api/imports/templates/{src}")
        assert r.status_code == 200
        assert "INR" in r.text

    # 2. Missing required feed blocks initial reconciliation
    bad_run = client.post("/api/runs", json={"as_of_date": "2026-11-12"}, headers={"X-CSRF-Token": csrf})
    assert bad_run.status_code == 400
    assert "MISSING_REQUIRED_FEEDS" in bad_run.json()["detail"]

    # 3. Missing headers rejected with 422
    bad_header = client.post(
        "/api/imports/preview",
        data={"source_type": "payments_ledger"},
        files={"file": ("bad.csv", b"source_entry_id,merchant_id\nL1,M1\n", "text/csv")},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_header.status_code == 422

    # 4. Mixed valid & invalid rows -> valid accepted, invalid quarantined; distinct source IDs sharing business ref preserved!
    mixed_csv = (
        "source_entry_id,merchant_id,gateway,payment_reference,payment_date,payment_channel,gross_amount,refund_amount,currency\n"
        "L-OK-1,M_RETAIL_01,RAZORPAY,REF-OK-1,2026-11-10,UPI,500.00,0.00,INR\n"
        "L-DUP-A,M_RETAIL_01,RAZORPAY,REF-SHARED-1,2026-11-10,UPI,300.00,0.00,INR\n"
        "L-DUP-B,M_RETAIL_01,RAZORPAY,REF-SHARED-1,2026-11-10,UPI,300.00,0.00,INR\n"
        "L-BAD-MONEY,M_RETAIL_01,RAZORPAY,REF-BAD-1,2026-11-10,UPI,100.123,0.00,INR\n"
        "L-BAD-DATE,M_RETAIL_01,RAZORPAY,REF-BAD-2,2026-99-99,UPI,100.00,0.00,INR\n"
        "L-BAD-CCY,M_RETAIL_01,RAZORPAY,REF-BAD-3,2026-11-10,UPI,100.00,0.00,USD\n"
    ).encode("utf-8")

    prev = client.post(
        "/api/imports/preview",
        data={"source_type": "payments_ledger"},
        files={"file": ("mixed.csv", mixed_csv, "text/csv")},
        headers={"X-CSRF-Token": csrf},
    )
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["accepted_rows"] == 3
    assert pdata["rejected_rows"] == 3

    confirm = client.post(
        f"/api/imports/{pdata['import_batch_id']}/confirm",
        headers={"X-CSRF-Token": csrf},
    )
    assert confirm.status_code == 200
    assert confirm.json()["accepted_rows"] == 3
    assert confirm.json()["quarantined_rows"] == 3

    quarantine = client.get(f"/api/imports/{pdata['import_batch_id']}/quarantine").json()
    assert len(quarantine) == 3

    # 5. Repeated identical file does NOT duplicate rows
    repeat = client.post(
        "/api/imports/preview",
        data={"source_type": "payments_ledger"},
        files={"file": ("mixed_copy.csv", mixed_csv, "text/csv")},
        headers={"X-CSRF-Token": csrf},
    )
    assert repeat.status_code == 200
    assert repeat.json()["already_committed_identical"] is True
    assert repeat.json()["accepted_rows"] == 0

    # 6. Repeated source_entry_id with DIFFERENT amount triggers CONFLICT & preserves committed source row
    conflict_csv = (
        "source_entry_id,merchant_id,gateway,payment_reference,payment_date,payment_channel,gross_amount,refund_amount,currency\n"
        "L-OK-1,M_RETAIL_01,RAZORPAY,REF-OK-1,2026-11-10,UPI,999.00,0.00,INR\n"
    ).encode("utf-8")
    conf_prev = client.post(
        "/api/imports/preview",
        data={"source_type": "payments_ledger"},
        files={"file": ("conflict.csv", conflict_csv, "text/csv")},
        headers={"X-CSRF-Token": csrf},
    )
    assert conf_prev.status_code == 200
    cdata = conf_prev.json()
    assert cdata["conflict_rows"] == 1
    assert cdata["accepted_rows"] == 0
