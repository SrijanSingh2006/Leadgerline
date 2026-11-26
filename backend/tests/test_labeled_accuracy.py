"""Accuracy & coverage evaluation against independently labeled ground-truth test cases."""

import csv
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.services.demo_data import BANK_HEADERS, GATEWAY_HEADERS, LEDGER_HEADERS
from tests.conftest import register_and_get_csrf


def test_labeled_accuracy_and_coverage(client: TestClient) -> None:
    fixture_path = Path(__file__).resolve().parent / "fixtures" / "labeled_recon_cases.json"
    suite = json.loads(fixture_path.read_text(encoding="utf-8"))
    cases = suite["cases"]

    led_buf, gw_buf, bnk_buf = io.StringIO(), io.StringIO(), io.StringIO()
    lw, gw, bw = csv.writer(led_buf), csv.writer(gw_buf), csv.writer(bnk_buf)
    lw.writerow(LEDGER_HEADERS)
    gw.writerow(GATEWAY_HEADERS)
    bw.writerow(BANK_HEADERS)

    for idx, c in enumerate(cases, start=1):
        if c["ledger_gross"] is not None:
            lw.writerow([
                f"LED-EV-{idx:03d}", c["merchant_id"], c["gateway"], c["payment_reference"],
                c["payment_date"], c["payment_channel"], c["ledger_gross"], c["ledger_refund"], "INR",
            ])
            if c.get("duplicate_ledger_row"):
                lw.writerow([
                    f"LED-EV-{idx:03d}-B", c["merchant_id"], c["gateway"], c["payment_reference"],
                    c["payment_date"], c["payment_channel"], c["ledger_gross"], c["ledger_refund"], "INR",
                ])
        if c["gw_gross"] is not None:
            gw.writerow([
                f"GW-EV-{idx:03d}", c["merchant_id"], c["gateway"], c["payment_reference"],
                c["payment_date"], c["batch_id"], c["gw_gross"], c["gw_fee"], c["gw_refund"], c["gw_adj"], "INR",
            ])
        if c["bank_deposit"] is not None:
            bw.writerow([
                f"BNK-EV-{idx:03d}", c["merchant_id"], c["gateway"], c["batch_id"],
                f"UTR-EV-{idx:03d}", c["bank_posting_date"], c["bank_deposit"], "INR",
            ])

    user = register_and_get_csrf(client, "eval@example.com")
    csrf = user["csrf_token"]
    for src, buf in (
        ("payments_ledger", led_buf),
        ("gateway_settlements", gw_buf),
        ("bank_statements", bnk_buf),
    ):
        prev = client.post(
            "/api/imports/preview",
            data={"source_type": src},
            files={"file": (f"{src}.csv", buf.getvalue().encode("utf-8"), "text/csv")},
            headers={"X-CSRF-Token": csrf},
        ).json()
        assert client.post(f"/api/imports/{prev['import_batch_id']}/confirm", headers={"X-CSRF-Token": csrf}).status_code == 200

    run = client.post("/api/runs", json={"as_of_date": suite["as_of_date"]}, headers={"X-CSRF-Token": csrf}).json()
    run_id = run["id"]

    p_items = {
        p["payment_reference_display"]: p
        for p in client.get(f"/api/recon/payments?run_id={run_id}&page_size=100").json()["items"]
    }
    s_items = {
        s["settlement_batch_display"]: s
        for s in client.get(f"/api/recon/settlements?run_id={run_id}&page_size=100").json()["items"]
    }

    total_payment_cases = len(cases)
    covered_payment_cases = 0
    correct_payment_cases = 0
    false_matches = 0

    settlement_cases = [c for c in cases if c["expected_settlement_status"] is not None]
    correct_settlement_cases = 0

    for c in cases:
        actual_p = p_items.get(c["payment_reference"])
        if actual_p is not None:
            covered_payment_cases += 1
            if actual_p["primary_status"] == c["expected_payment_status"]:
                correct_payment_cases += 1
            elif actual_p["primary_status"] == "MATCHED" and c["expected_payment_status"] != "MATCHED":
                false_matches += 1

        if c["expected_settlement_status"] is not None:
            actual_s = s_items.get(c["batch_id"])
            assert actual_s is not None, f"Missing settlement output for {c['case_id']}"
            if actual_s["primary_status"] == c["expected_settlement_status"]:
                correct_settlement_cases += 1

    coverage = covered_payment_cases / total_payment_cases
    payment_accuracy = correct_payment_cases / total_payment_cases
    settlement_accuracy = correct_settlement_cases / len(settlement_cases)

    assert coverage == 1.0
    assert false_matches == 0
    assert payment_accuracy == 1.0
    assert settlement_accuracy == 1.0
