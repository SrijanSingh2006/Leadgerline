"""Tests for CSV/XLSX report parity with dashboard, formula injection protection, and Excel workbook structure."""

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tests.conftest import ROOT_DIR, register_and_get_csrf


def test_reports_match_dashboard_and_sanitize_formula_injection(client: TestClient) -> None:
    user = register_and_get_csrf(client, "reports@example.com")
    csrf = user["csrf_token"]

    # Upload rows containing formula injection payload in payment_reference
    led = (
        "source_entry_id,merchant_id,gateway,payment_reference,payment_date,payment_channel,gross_amount,refund_amount,currency\n"
        "L-INJ-1,M_RETAIL_01,RAZORPAY,=CMD|' /C calc'!A0,2026-11-10,UPI,1000.00,0.00,INR\n"
    ).encode("utf-8")
    gw = (
        "source_entry_id,merchant_id,gateway,payment_reference,payment_date,settlement_batch_id,gross_amount,fee_amount,refund_amount,adjustment_amount,currency\n"
        "G-INJ-1,M_RETAIL_01,RAZORPAY,=CMD|' /C calc'!A0,2026-11-10,BATCH-INJ-01,1000.00,20.00,0.00,0.00,INR\n"
    ).encode("utf-8")
    bnk = (
        "bank_entry_id,merchant_id,gateway,settlement_batch_id,bank_reference,posting_date,deposit_amount,currency\n"
        "B-INJ-1,M_RETAIL_01,RAZORPAY,BATCH-INJ-01,+SUM(1+1),2026-11-11,975.00,INR\n"
    ).encode("utf-8")

    for src, payload in (("payments_ledger", led), ("gateway_settlements", gw), ("bank_statements", bnk)):
        p = client.post(
            "/api/imports/preview",
            data={"source_type": src},
            files={"file": (f"{src}.csv", payload, "text/csv")},
            headers={"X-CSRF-Token": csrf},
        ).json()
        assert client.post(f"/api/imports/{p['import_batch_id']}/confirm", headers={"X-CSRF-Token": csrf}).status_code == 200

    run = client.post("/api/runs", json={"as_of_date": "2026-11-12"}, headers={"X-CSRF-Token": csrf}).json()
    run_id = run["id"]

    # Dashboard parity with finance summary CSV
    dash = client.get(f"/api/recon/dashboard?run_id={run_id}").json()
    assert dash["run"]["summary_metrics"]["bank_signed_variance_paise"] == -500

    fin_csv = client.get(f"/api/reports/download?run_id={run_id}&report_type=finance_summary&fmt=csv")
    assert fin_csv.status_code == 200
    rows = list(csv.reader(io.StringIO(fin_csv.content.decode("utf-8-sig"))))
    metric_map = {r[0]: r[1] for r in rows[1:]}
    assert metric_map["Level B Signed Bank Variance (INR, excl. Pending)"] == "-5.00"

    # Payment CSV & XLSX neutralize formula injection in uploaded text
    pay_csv = client.get(f"/api/reports/download?run_id={run_id}&report_type=payment_results&fmt=csv")
    assert "'=CMD" in pay_csv.content.decode("utf-8-sig")

    wb_resp = client.get(f"/api/reports/download?run_id={run_id}&report_type=control_workbook&fmt=xlsx")
    assert wb_resp.status_code == 200
    wb = load_workbook(io.BytesIO(wb_resp.content), data_only=False)
    assert set(wb.sheetnames) == {
        "Executive_Control",
        "Payments_Ledger",
        "Gateway_Settlements",
        "Bank_Statements",
        "Payment_Recon",
        "Settlement_Recon",
        "Exceptions_Register",
    }
    # Untrusted text sanitized while intentional workbook formulas preserved!
    assert str(wb["Payments_Ledger"]["D2"].value).startswith("'=CMD")
    assert str(wb["Settlement_Recon"]["L2"].value).startswith("=H2-I2-J2+K2")
    assert "_xlfn.XLOOKUP" in str(wb["Payment_Recon"]["F2"].value)
    assert "SUMIFS(" in str(wb["Settlement_Recon"]["H2"].value)


def test_standalone_excel_workbook_artifact_integrity() -> None:
    xlsx_path: Path = ROOT_DIR / "excel" / "Ledgerline_Control_Workbook.xlsx"
    assert xlsx_path.exists()
    wb = load_workbook(xlsx_path, data_only=False)
    assert "Executive_Control" in wb.sheetnames
    assert len(wb["Payments_Ledger"].tables) == 1
    assert len(wb["Gateway_Settlements"].tables) == 1
    assert len(wb["Bank_Statements"].tables) == 1
    assert len(wb["Payment_Recon"].tables) == 1
    assert len(wb["Settlement_Recon"].tables) == 1
    assert len(wb["Exceptions_Register"].tables) == 1
    assert "ABS(D6)<=0.01" in str(wb["Executive_Control"]["E6"].value)
    assert len(wb["Settlement_Recon"].conditional_formatting) >= 2
