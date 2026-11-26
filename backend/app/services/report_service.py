"""CSV and formatted openpyxl Excel report exports + Reconciliation Control Workbook builder."""

import csv
import io
from decimal import Decimal
from typing import Any, Dict, List
from uuid import UUID

import psycopg
from fastapi import HTTPException, status
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from app.config import get_settings
from app.security import sanitize_spreadsheet_text
from app.services.recon_service import get_run_by_id


def _paise_num(paise: Optional[int] if False else Any) -> float:
    return float(Decimal(int(paise or 0)) / Decimal(100))


def _paise_str(paise: Any) -> str:
    val = Decimal(int(paise or 0)) / Decimal(100)
    return f"{val:.2f}"


def _fetch_report_bundle(conn: psycopg.Connection, workspace_id: UUID, run_id: UUID) -> Dict[str, Any]:
    settings = get_settings()
    run = get_run_by_id(conn, workspace_id, run_id)
    if run["status"] != "COMPLETED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reports can only be generated for completed reconciliation runs.",
        )

    max_rows = settings.max_export_rows
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rpr.*
            FROM reconciliation_payment_results rpr
            WHERE rpr.workspace_id = %s AND rpr.run_id = %s
            ORDER BY rpr.payment_date ASC, rpr.id ASC
            LIMIT %s
            """,
            (workspace_id, run_id, max_rows),
        )
        payments = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT rsr.*
            FROM reconciliation_settlement_results rsr
            WHERE rsr.workspace_id = %s AND rsr.run_id = %s
            ORDER BY rsr.batch_payment_date ASC NULLS LAST, rsr.id ASC
            LIMIT %s
            """,
            (workspace_id, run_id, max_rows),
        )
        settlements = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT e.*, u.email AS resolved_by_email
            FROM exceptions e
            LEFT JOIN users u ON u.id = e.resolved_by
            WHERE e.workspace_id = %s AND e.run_id = %s
            ORDER BY e.exposure_paise DESC, e.id ASC
            LIMIT %s
            """,
            (workspace_id, run_id, max_rows),
        )
        exceptions = [dict(r) for r in cur.fetchall()]

        max_imp = run.get("snapshot_max_import_id") or 2147483647
        cur.execute(
            """
            SELECT pl.*
            FROM payments_ledger pl
            JOIN import_batches ib ON ib.id = pl.import_batch_id
            WHERE pl.workspace_id = %s AND ib.status = 'COMMITTED'
              AND ib.committed_at <= %s AND ib.id <= %s AND pl.payment_date <= %s
            ORDER BY pl.payment_date ASC, pl.id ASC
            LIMIT %s
            """,
            (workspace_id, run["cutoff_ts"], max_imp, run["as_of_date"], max_rows),
        )
        ledger_rows = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT gs.*
            FROM gateway_settlements gs
            JOIN import_batches ib ON ib.id = gs.import_batch_id
            WHERE gs.workspace_id = %s AND ib.status = 'COMMITTED'
              AND ib.committed_at <= %s AND ib.id <= %s AND gs.payment_date <= %s
            ORDER BY gs.payment_date ASC, gs.id ASC
            LIMIT %s
            """,
            (workspace_id, run["cutoff_ts"], max_imp, run["as_of_date"], max_rows),
        )
        gateway_rows = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT bs.*
            FROM bank_statements bs
            JOIN import_batches ib ON ib.id = bs.import_batch_id
            WHERE bs.workspace_id = %s AND ib.status = 'COMMITTED'
              AND ib.committed_at <= %s AND ib.id <= %s AND bs.posting_date <= %s
            ORDER BY bs.posting_date ASC, bs.id ASC
            LIMIT %s
            """,
            (workspace_id, run["cutoff_ts"], max_imp, run["as_of_date"], max_rows),
        )
        bank_rows = [dict(r) for r in cur.fetchall()]

    return {
        "run": run,
        "payments": payments,
        "settlements": settlements,
        "exceptions": exceptions,
        "ledger_rows": ledger_rows,
        "gateway_rows": gateway_rows,
        "bank_rows": bank_rows,
    }


def _build_finance_summary_rows(run: Dict[str, Any]) -> List[List[Any]]:
    m = run["summary_metrics"]
    p_tot = int(m.get("payment_total", 0))
    p_mat = int(m.get("payment_matched", 0))
    s_tot = int(m.get("settlement_total", 0))
    s_elig = int(m.get("settlement_eligible_settled", 0))
    s_mat = int(m.get("settlement_matched", 0))
    s_pnd = int(m.get("settlement_pending", 0))

    p_rate = f"{(p_mat / p_tot * 100):.2f}%" if p_tot else "0.00%"
    s_rate = f"{(s_mat / s_elig * 100):.2f}%" if s_elig else "0.00%"

    return [
        ["Run ID", str(run["id"]), "Synthetic demo data disclaimer applies"],
        ["As-Of Business Date (IST)", str(run["as_of_date"]), "Asia/Kolkata cutoff date"],
        ["Cutoff Timestamp (UTC)", str(run["cutoff_ts"]), "Committed import boundary"],
        ["Rule Version", f"v{run.get('rule_version_number', '')} - {sanitize_spreadsheet_text(run.get('rule_version_name', ''))}", "Contracted fee & SLA window rule"],
        ["Transaction Match Rate", p_rate, f"{p_mat} matched / {p_tot} total payment keys"],
        ["Settlement Match Rate (Excl. Pending)", s_rate, f"{s_mat} settled & matched / {s_elig} due batches ({s_pnd} pending within window)"],
        ["Ledger Gross Collected (INR)", _paise_str(m.get("ledger_gross_paise", 0)), "Total gross from internal ledger"],
        ["Gateway Gross Settled (INR)", _paise_str(m.get("gw_gross_paise", 0)), "Total gross in gateway detail"],
        ["Expected Contracted Fee (INR)", _paise_str(m.get("expected_fee_paise", 0)), "Computed via fn_expected_fee_paise"],
        ["Actual Reported Gateway Fee (INR)", _paise_str(m.get("actual_fee_paise", 0)), "Fee deducted by gateway"],
        ["Level A Fee Variance (INR, signed)", _paise_str(m.get("fee_variance_paise", 0)), "Actual minus expected fee on FEE_VARIANCE breaks"],
        ["Expected Bank Credit (INR)", _paise_str(m.get("expected_bank_credit_paise", 0)), "GW Gross - GW Fee - GW Refund + Signed Adjustments"],
        ["Actual Bank Deposit (INR)", _paise_str(m.get("actual_bank_deposit_paise", 0)), "Total credited in bank statements"],
        ["Pending Bank Credit (INR)", _paise_str(m.get("pending_bank_credit_paise", 0)), "Expected credit still within settlement SLA window"],
        ["Level B Signed Bank Variance (INR, excl. Pending)", _paise_str(m.get("bank_signed_variance_paise", 0)), "Actual Bank Deposit minus Expected Bank Credit"],
        ["Total Exception Count", int(m.get("total_exceptions", 0)), f"{int(m.get('total_open_exceptions', 0))} open/in-review"],
        ["Total Exception Exposure (INR, absolute)", _paise_str(m.get("total_exception_exposure_paise", 0)), "Sum of absolute Level A + Level B exposures without double counting"],
    ]


def export_csv_report(conn: psycopg.Connection, workspace_id: UUID, run_id: UUID, report_type: str) -> bytes:
    bundle = _fetch_report_bundle(conn, workspace_id, run_id)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")

    if report_type == "finance_summary":
        writer.writerow(["Metric", "Value", "Denominator / Definition"])
        for row in _build_finance_summary_rows(bundle["run"]):
            writer.writerow([row[0], row[1], sanitize_spreadsheet_text(row[2])])
    elif report_type == "payment_results":
        writer.writerow([
            "Merchant ID", "Gateway", "Payment Reference", "Payment Date", "Channel",
            "Settlement Batch", "Primary Status", "Reason Flags",
            "Ledger Gross (INR)", "Gateway Gross (INR)", "Ledger Refund (INR)", "Gateway Refund (INR)",
            "Expected Fee (INR)", "Actual Fee (INR)", "Amount Variance (INR)", "Refund Variance (INR)", "Fee Variance (INR)",
        ])
        for p in bundle["payments"]:
            writer.writerow([
                sanitize_spreadsheet_text(p["merchant_id"]),
                sanitize_spreadsheet_text(p["gateway"]),
                sanitize_spreadsheet_text(p["payment_reference_display"]),
                str(p["payment_date"]),
                sanitize_spreadsheet_text(p["payment_channel"]),
                sanitize_spreadsheet_text(p.get("settlement_batch_id") or ""),
                p["primary_status"],
                sanitize_spreadsheet_text(",".join(p.get("reason_flags") or [])),
                _paise_str(p["ledger_gross_paise"]),
                _paise_str(p["gw_gross_paise"]),
                _paise_str(p["ledger_refund_paise"]),
                _paise_str(p["gw_refund_paise"]),
                _paise_str(p["expected_fee_paise"]),
                _paise_str(p["actual_fee_paise"]),
                _paise_str(p["amount_variance_paise"]),
                _paise_str(p["refund_variance_paise"]),
                _paise_str(p["fee_variance_paise"]),
            ])
    elif report_type == "settlement_results":
        writer.writerow([
            "Merchant ID", "Gateway", "Settlement Batch", "Batch Payment Date", "Settlement Due Date",
            "Bank Posting Date", "Payment Count", "Primary Status", "Reason Flags",
            "GW Gross (INR)", "GW Fee (INR)", "GW Refund (INR)", "GW Adjustment (INR)",
            "Expected Bank Credit (INR)", "Actual Bank Deposit (INR)", "Bank Variance (INR)",
        ])
        for s in bundle["settlements"]:
            writer.writerow([
                sanitize_spreadsheet_text(s["merchant_id"]),
                sanitize_spreadsheet_text(s["gateway"]),
                sanitize_spreadsheet_text(s["settlement_batch_display"]),
                str(s["batch_payment_date"] or ""),
                str(s["settlement_due_date"] or ""),
                str(s["bank_posting_date"] or ""),
                s["payment_count"],
                s["primary_status"],
                sanitize_spreadsheet_text(",".join(s.get("reason_flags") or [])),
                _paise_str(s["gw_gross_paise"]),
                _paise_str(s["gw_fee_paise"]),
                _paise_str(s["gw_refund_paise"]),
                _paise_str(s["gw_adjustment_paise"]),
                _paise_str(s["expected_bank_credit_paise"]),
                _paise_str(s["actual_bank_deposit_paise"]),
                _paise_str(s["bank_variance_paise"]),
            ])
    elif report_type == "exceptions":
        writer.writerow([
            "Exception ID", "Level", "Merchant ID", "Gateway", "Reference Key",
            "Exception Code", "Review Status", "Age (Days)", "Signed Variance (INR)",
            "Absolute Exposure (INR)", "Reason Summary", "Recommendation",
            "Latest Reason", "Latest Note", "Resolved By", "Resolved At",
        ])
        for e in bundle["exceptions"]:
            writer.writerow([
                str(e["id"]),
                e["level"],
                sanitize_spreadsheet_text(e["merchant_id"]),
                sanitize_spreadsheet_text(e["gateway"]),
                sanitize_spreadsheet_text(e["reference_key"]),
                e["exception_code"],
                e["review_status"],
                e["age_days"],
                _paise_str(e["signed_variance_paise"]),
                _paise_str(e["exposure_paise"]),
                sanitize_spreadsheet_text(e["reason_summary"]),
                sanitize_spreadsheet_text(e["recommendation"]),
                sanitize_spreadsheet_text(e.get("latest_reason") or ""),
                sanitize_spreadsheet_text(e.get("latest_note") or ""),
                sanitize_spreadsheet_text(e.get("resolved_by_email") or ""),
                str(e.get("resolved_at") or ""),
            ])
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported CSV report type.")

    return buf.getvalue().encode("utf-8-sig")


def build_control_workbook(bundle: Dict[str, Any]) -> Workbook:
    """Build a multi-sheet formatted Excel Reconciliation Control Workbook with Tables, SUMIFS, XLOOKUP, and Conditional Formatting."""
    wb = Workbook()
    # Styles
    navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    slate_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    red_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    amber_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    green_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    bold_font = Font(name="Calibri", size=11, bold=True, color="0F172A")
    inr_fmt = '₹#,##0.00;-"₹"#,##0.00;"₹"0.00'
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    def _style_table_sheet(ws, headers: List[str], rows: List[List[Any]], table_name: str, money_cols: List[int]) -> None:
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.font = header_font
            c.fill = navy_fill
            c.alignment = Alignment(horizontal="left", vertical="center")
        for r in rows:
            ws.append(r)
        max_r = max(2, len(rows) + 1)
        if not rows:
            ws.append(["" for _ in headers])
        for row_idx in range(2, max_r + 1):
            for col_idx in money_cols:
                ws.cell(row=row_idx, column=col_idx).number_format = inr_fmt
        ref = f"A1:{get_column_letter(len(headers))}{max_r}"
        tbl = Table(displayName=table_name, ref=ref)
        tbl.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(tbl)
        ws.freeze_panes = "A2"
        for col_idx in range(1, len(headers) + 1):
            max_len = max(
                [len(str(ws.cell(row=r_i, column=col_idx).value or "")) for r_i in range(1, min(max_r + 1, 80))],
                default=12,
            )
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 13), 42)

    # Sheet 1: Executive_Control (created first)
    ws_ctrl = wb.active
    ws_ctrl.title = "Executive_Control"

    # Sheet 2: Payments_Ledger
    ws_led = wb.create_sheet("Payments_Ledger")
    led_headers = [
        "source_entry_id", "merchant_id", "gateway", "payment_reference",
        "norm_payment_ref", "payment_date", "payment_channel", "gross_amount", "refund_amount", "currency"
    ]
    led_table_rows = [
        [
            sanitize_spreadsheet_text(r["source_entry_id"]),
            sanitize_spreadsheet_text(r["merchant_id"]),
            sanitize_spreadsheet_text(r["gateway"]),
            sanitize_spreadsheet_text(r["payment_reference"]),
            sanitize_spreadsheet_text(r["norm_payment_ref"]),
            str(r["payment_date"]),
            sanitize_spreadsheet_text(r["payment_channel"]),
            _paise_num(r["gross_paise"]),
            _paise_num(r["refund_paise"]),
            "INR",
        ]
        for r in bundle["ledger_rows"]
    ]
    _style_table_sheet(ws_led, led_headers, led_table_rows, "tbl_payments_ledger", [8, 9])

    # Sheet 3: Gateway_Settlements
    ws_gw = wb.create_sheet("Gateway_Settlements")
    gw_headers = [
        "source_entry_id", "merchant_id", "gateway", "payment_reference", "norm_payment_ref",
        "payment_date", "settlement_batch_id", "norm_batch_ref", "gross_amount", "fee_amount",
        "refund_amount", "adjustment_amount", "currency"
    ]
    gw_table_rows = [
        [
            sanitize_spreadsheet_text(r["source_entry_id"]),
            sanitize_spreadsheet_text(r["merchant_id"]),
            sanitize_spreadsheet_text(r["gateway"]),
            sanitize_spreadsheet_text(r["payment_reference"]),
            sanitize_spreadsheet_text(r["norm_payment_ref"]),
            str(r["payment_date"]),
            sanitize_spreadsheet_text(r["settlement_batch_id"]),
            sanitize_spreadsheet_text(r["norm_batch_ref"]),
            _paise_num(r["gross_paise"]),
            _paise_num(r["fee_paise"]),
            _paise_num(r["refund_paise"]),
            _paise_num(r["adjustment_paise"]),
            "INR",
        ]
        for r in bundle["gateway_rows"]
    ]
    _style_table_sheet(ws_gw, gw_headers, gw_table_rows, "tbl_gateway_settlements", [9, 10, 11, 12])

    # Sheet 4: Bank_Statements
    ws_bnk = wb.create_sheet("Bank_Statements")
    bnk_headers = [
        "bank_entry_id", "merchant_id", "gateway", "settlement_batch_id",
        "bank_reference", "norm_batch_ref", "posting_date", "deposit_amount", "currency"
    ]
    bnk_table_rows = [
        [
            sanitize_spreadsheet_text(r["bank_entry_id"]),
            sanitize_spreadsheet_text(r["merchant_id"]),
            sanitize_spreadsheet_text(r["gateway"]),
            sanitize_spreadsheet_text(r["settlement_batch_id"]),
            sanitize_spreadsheet_text(r["bank_reference"]),
            sanitize_spreadsheet_text(r["norm_batch_ref"]),
            str(r["posting_date"]),
            _paise_num(r["deposit_paise"]),
            "INR",
        ]
        for r in bundle["bank_rows"]
    ]
    _style_table_sheet(ws_bnk, bnk_headers, bnk_table_rows, "tbl_bank_statements", [8])

    # Sheet 5: Payment_Recon (uses XLOOKUP + SUMIFS + variance formulas + Conditional Formatting!)
    ws_pr = wb.create_sheet("Payment_Recon")
    pr_headers = [
        "merchant_id", "gateway", "payment_reference", "norm_payment_ref", "payment_date",
        "channel_xlookup", "ledger_gross_sumifs", "gw_gross_sumifs", "amount_variance",
        "expected_fee_inr", "actual_fee_sumifs", "fee_variance", "primary_status", "reason_flags"
    ]
    led_end = max(2, len(led_table_rows) + 1)
    gw_end = max(2, len(gw_table_rows) + 1)
    pr_rows = []
    for idx, p in enumerate(bundle["payments"], start=2):
        pr_rows.append([
            sanitize_spreadsheet_text(p["merchant_id"]),
            sanitize_spreadsheet_text(p["gateway"]),
            sanitize_spreadsheet_text(p["payment_reference_display"]),
            sanitize_spreadsheet_text(p["norm_payment_ref"]),
            str(p["payment_date"]),
            f'=IFERROR(_xlfn.XLOOKUP(D{idx},Payments_Ledger!$E$2:$E${led_end},Payments_Ledger!$G$2:$G${led_end},"UNMAPPED"),"UNMAPPED")',
            f'=SUMIFS(Payments_Ledger!$H$2:$H${led_end},Payments_Ledger!$B$2:$B${led_end},A{idx},Payments_Ledger!$C$2:$C${led_end},B{idx},Payments_Ledger!$E$2:$E${led_end},D{idx})',
            f'=SUMIFS(Gateway_Settlements!$I$2:$I${gw_end},Gateway_Settlements!$B$2:$B${gw_end},A{idx},Gateway_Settlements!$C$2:$C${gw_end},B{idx},Gateway_Settlements!$E$2:$E${gw_end},D{idx})',
            f'=H{idx}-G{idx}',
            _paise_num(p["expected_fee_paise"]),
            f'=SUMIFS(Gateway_Settlements!$J$2:$J${gw_end},Gateway_Settlements!$B$2:$B${gw_end},A{idx},Gateway_Settlements!$C$2:$C${gw_end},B{idx},Gateway_Settlements!$E$2:$E${gw_end},D{idx})',
            f'=K{idx}-J{idx}',
            p["primary_status"],
            sanitize_spreadsheet_text(",".join(p.get("reason_flags") or [])),
        ])
    _style_table_sheet(ws_pr, pr_headers, pr_rows, "tbl_payment_recon", [7, 8, 9, 10, 11, 12])
    pr_end = max(2, len(pr_rows) + 1)
    ws_pr.conditional_formatting.add(
        f"M2:M{pr_end}",
        CellIsRule(operator="notEqual", formula=['"MATCHED"'], fill=amber_fill),
    )
    ws_pr.conditional_formatting.add(
        f"M2:M{pr_end}",
        CellIsRule(operator="equal", formula=['"MATCHED"'], fill=green_fill),
    )
    ws_pr.conditional_formatting.add(
        f"L2:L{pr_end}",
        CellIsRule(operator="greaterThan", formula=["1"], fill=red_fill),
    )

    # Sheet 6: Settlement_Recon (SUMIFS rollups + Expected Bank Credit formula + Shortfall check!)
    ws_sr = wb.create_sheet("Settlement_Recon")
    sr_headers = [
        "merchant_id", "gateway", "settlement_batch", "norm_batch_ref", "batch_payment_date",
        "settlement_due_date", "bank_posting_date", "gw_gross_sumifs", "gw_fee_sumifs",
        "gw_refund_sumifs", "gw_adj_sumifs", "expected_bank_credit", "actual_bank_deposit_sumifs",
        "bank_variance", "primary_status", "reason_flags"
    ]
    bnk_end = max(2, len(bnk_table_rows) + 1)
    sr_rows = []
    for idx, s in enumerate(bundle["settlements"], start=2):
        sr_rows.append([
            sanitize_spreadsheet_text(s["merchant_id"]),
            sanitize_spreadsheet_text(s["gateway"]),
            sanitize_spreadsheet_text(s["settlement_batch_display"]),
            sanitize_spreadsheet_text(s["norm_batch_ref"]),
            str(s["batch_payment_date"] or ""),
            str(s["settlement_due_date"] or ""),
            str(s["bank_posting_date"] or ""),
            f'=SUMIFS(Gateway_Settlements!$I$2:$I${gw_end},Gateway_Settlements!$B$2:$B${gw_end},A{idx},Gateway_Settlements!$C$2:$C${gw_end},B{idx},Gateway_Settlements!$H$2:$H${gw_end},D{idx})',
            f'=SUMIFS(Gateway_Settlements!$J$2:$J${gw_end},Gateway_Settlements!$B$2:$B${gw_end},A{idx},Gateway_Settlements!$C$2:$C${gw_end},B{idx},Gateway_Settlements!$H$2:$H${gw_end},D{idx})',
            f'=SUMIFS(Gateway_Settlements!$K$2:$K${gw_end},Gateway_Settlements!$B$2:$B${gw_end},A{idx},Gateway_Settlements!$C$2:$C${gw_end},B{idx},Gateway_Settlements!$H$2:$H${gw_end},D{idx})',
            f'=SUMIFS(Gateway_Settlements!$L$2:$L${gw_end},Gateway_Settlements!$B$2:$B${gw_end},A{idx},Gateway_Settlements!$C$2:$C${gw_end},B{idx},Gateway_Settlements!$H$2:$H${gw_end},D{idx})',
            f'=H{idx}-I{idx}-J{idx}+K{idx}',
            f'=SUMIFS(Bank_Statements!$H$2:$H${bnk_end},Bank_Statements!$B$2:$B${bnk_end},A{idx},Bank_Statements!$C$2:$C${bnk_end},B{idx},Bank_Statements!$F$2:$F${bnk_end},D{idx})',
            f'=M{idx}-L{idx}',
            s["primary_status"],
            sanitize_spreadsheet_text(",".join(s.get("reason_flags") or [])),
        ])
    _style_table_sheet(ws_sr, sr_headers, sr_rows, "tbl_settlement_recon", [8, 9, 10, 11, 12, 13, 14])
    sr_end = max(2, len(sr_rows) + 1)
    ws_sr.conditional_formatting.add(
        f"N2:N{sr_end}",
        CellIsRule(operator="lessThan", formula=["0"], fill=red_fill),
    )
    ws_sr.conditional_formatting.add(
        f"O2:O{sr_end}",
        CellIsRule(operator="equal", formula=['"SHORT_SETTLEMENT"'], fill=red_fill),
    )
    ws_sr.conditional_formatting.add(
        f"O2:O{sr_end}",
        CellIsRule(operator="equal", formula=['"MATCHED"'], fill=green_fill),
    )

    # Sheet 7: Exceptions_Register
    ws_ex = wb.create_sheet("Exceptions_Register")
    ex_headers = [
        "exception_id", "level", "merchant_id", "gateway", "reference_key", "exception_code",
        "review_status", "age_days", "signed_variance_inr", "exposure_inr",
        "reason_summary", "recommendation", "latest_reason"
    ]
    ex_rows = [
        [
            str(e["id"]),
            e["level"],
            sanitize_spreadsheet_text(e["merchant_id"]),
            sanitize_spreadsheet_text(e["gateway"]),
            sanitize_spreadsheet_text(e["reference_key"]),
            e["exception_code"],
            e["review_status"],
            e["age_days"],
            _paise_num(e["signed_variance_paise"]),
            _paise_num(e["exposure_paise"]),
            sanitize_spreadsheet_text(e["reason_summary"]),
            sanitize_spreadsheet_text(e["recommendation"]),
            sanitize_spreadsheet_text(e.get("latest_reason") or ""),
        ]
        for e in bundle["exceptions"]
    ]
    _style_table_sheet(ws_ex, ex_headers, ex_rows, "tbl_exceptions", [9, 10])
    ex_end = max(2, len(ex_rows) + 1)
    ws_ex.conditional_formatting.add(
        f"G2:G{ex_end}",
        CellIsRule(operator="equal", formula=['"OPEN"'], fill=red_fill),
    )
    ws_ex.conditional_formatting.add(
        f"G2:G{ex_end}",
        CellIsRule(operator="equal", formula=['"RESOLVED"'], fill=green_fill),
    )

    # Populate Executive_Control with dynamic Excel tie-out formulas + Gateway Summary Table!
    run = bundle["run"]
    ws_ctrl["A1"] = "Ledgerline — Three-Way Finance Control Workbook (Synthetic Data)"
    ws_ctrl["A1"].font = title_font
    ws_ctrl["A2"] = f"Run ID: {run['id']} | As-Of Date (IST): {run['as_of_date']} | Rule: v{run.get('rule_version_number', '')} ({run.get('rule_version_name', '')})"
    ws_ctrl["A4"] = "Independent Control Tie-Out"
    ws_ctrl["A4"].font = bold_font

    ctrl_headers = ["Control Check", "Source Feed Total", "Reconciled Sheet Total", "Tie-Out Diff", "Status"]
    for col_i, h in enumerate(ctrl_headers, start=1):
        c = ws_ctrl.cell(row=5, column=col_i, value=h)
        c.font = header_font
        c.fill = navy_fill

    ctrl_checks = [
        (
            "Internal Ledger Gross (INR)",
            f"=SUM(Payments_Ledger!H2:H{led_end})",
            f"=SUM(Payment_Recon!G2:G{pr_end})",
        ),
        (
            "Gateway Settlement Gross (INR)",
            f"=SUM(Gateway_Settlements!I2:I{gw_end})",
            f"=SUM(Settlement_Recon!H2:H{sr_end})",
        ),
        (
            "Gateway Reported Fees (INR)",
            f"=SUM(Gateway_Settlements!J2:J{gw_end})",
            f"=SUM(Settlement_Recon!I2:I{sr_end})",
        ),
        (
            "Bank Statement Deposits (INR)",
            f"=SUM(Bank_Statements!H2:H{bnk_end})",
            f"=SUM(Settlement_Recon!M2:M{sr_end})",
        ),
        (
            "Expected Bank Credit vs Actual Deposit Variance (INR)",
            f"=SUM(Settlement_Recon!M2:M{sr_end})-SUM(Settlement_Recon!L2:L{sr_end})",
            f"=SUM(Settlement_Recon!N2:N{sr_end})",
        ),
    ]

    for idx, (label, f_src, f_rec) in enumerate(ctrl_checks, start=6):
        ws_ctrl.cell(row=idx, column=1, value=label).border = thin_border
        c2 = ws_ctrl.cell(row=idx, column=2, value=f_src)
        c2.number_format = inr_fmt
        c2.border = thin_border
        c3 = ws_ctrl.cell(row=idx, column=3, value=f_rec)
        c3.number_format = inr_fmt
        c3.border = thin_border
        c4 = ws_ctrl.cell(row=idx, column=4, value=f"=ROUND(B{idx}-C{idx},2)")
        c4.number_format = inr_fmt
        c4.border = thin_border
        c5 = ws_ctrl.cell(row=idx, column=5, value=f'=IF(ABS(D{idx})<=0.01,"PASS","CHECK")')
        c5.border = thin_border

    ws_ctrl.conditional_formatting.add(
        "E6:E10",
        FormulaRule(formula=['E6="PASS"'], fill=green_fill),
    )
    ws_ctrl.conditional_formatting.add(
        "E6:E10",
        FormulaRule(formula=['E6="CHECK"'], fill=red_fill),
    )

    # Gateway Breakdown Matrix using SUMIFS / COUNTIFS
    ws_ctrl["A13"] = "Gateway Exposure & Settlement Matrix (Formula-Driven)"
    ws_ctrl["A13"].font = bold_font
    gw_sum_headers = [
        "Gateway", "Payments Count", "Expected Bank Credit", "Actual Bank Deposit",
        "Bank Variance", "Open Exceptions", "Open Exposure"
    ]
    for col_i, h in enumerate(gw_sum_headers, start=1):
        c = ws_ctrl.cell(row=14, column=col_i, value=h)
        c.font = header_font
        c.fill = navy_fill

    gateways = sorted({p["gateway"] for p in bundle["payments"]} | {s["gateway"] for s in bundle["settlements"]})
    for row_offset, gw in enumerate(gateways, start=15):
        ws_ctrl.cell(row=row_offset, column=1, value=gw).border = thin_border
        ws_ctrl.cell(row=row_offset, column=2, value=f'=COUNTIF(Payment_Recon!B2:B{pr_end},A{row_offset})').border = thin_border
        c3 = ws_ctrl.cell(row=row_offset, column=3, value=f'=SUMIF(Settlement_Recon!B2:B{sr_end},A{row_offset},Settlement_Recon!L2:L{sr_end})')
        c3.number_format = inr_fmt
        c3.border = thin_border
        c4 = ws_ctrl.cell(row=row_offset, column=4, value=f'=SUMIF(Settlement_Recon!B2:B{sr_end},A{row_offset},Settlement_Recon!M2:M{sr_end})')
        c4.number_format = inr_fmt
        c4.border = thin_border
        c5 = ws_ctrl.cell(row=row_offset, column=5, value=f'=D{row_offset}-C{row_offset}')
        c5.number_format = inr_fmt
        c5.border = thin_border
        ws_ctrl.cell(row=row_offset, column=6, value=f'=COUNTIFS(Exceptions_Register!D2:D{ex_end},A{row_offset},Exceptions_Register!G2:G{ex_end},"<>RESOLVED")').border = thin_border
        c7 = ws_ctrl.cell(row=row_offset, column=7, value=f'=SUMIFS(Exceptions_Register!J2:J{ex_end},Exceptions_Register!D2:D{ex_end},A{row_offset},Exceptions_Register!G2:G{ex_end},"<>RESOLVED")')
        c7.number_format = inr_fmt
        c7.border = thin_border

    for col_i, width in enumerate([44, 22, 24, 22, 18, 18, 20], start=1):
        ws_ctrl.column_dimensions[get_column_letter(col_i)].width = width

    return wb


def export_xlsx_report(conn: psycopg.Connection, workspace_id: UUID, run_id: UUID, report_type: str) -> bytes:
    bundle = _fetch_report_bundle(conn, workspace_id, run_id)
    if report_type == "control_workbook":
        wb = build_control_workbook(bundle)
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = report_type[:31]
        navy_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

        if report_type == "finance_summary":
            ws.append(["Metric", "Value", "Denominator / Definition"])
            for row in _build_finance_summary_rows(bundle["run"]):
                ws.append([row[0], row[1], sanitize_spreadsheet_text(row[2])])
        elif report_type == "payment_results":
            ws.append([
                "Merchant ID", "Gateway", "Payment Reference", "Payment Date", "Channel",
                "Settlement Batch", "Primary Status", "Reason Flags",
                "Ledger Gross", "Gateway Gross", "Expected Fee", "Actual Fee", "Fee Variance"
            ])
            for p in bundle["payments"]:
                ws.append([
                    sanitize_spreadsheet_text(p["merchant_id"]),
                    sanitize_spreadsheet_text(p["gateway"]),
                    sanitize_spreadsheet_text(p["payment_reference_display"]),
                    str(p["payment_date"]),
                    sanitize_spreadsheet_text(p["payment_channel"]),
                    sanitize_spreadsheet_text(p.get("settlement_batch_id") or ""),
                    p["primary_status"],
                    sanitize_spreadsheet_text(",".join(p.get("reason_flags") or [])),
                    _paise_num(p["ledger_gross_paise"]),
                    _paise_num(p["gw_gross_paise"]),
                    _paise_num(p["expected_fee_paise"]),
                    _paise_num(p["actual_fee_paise"]),
                    _paise_num(p["fee_variance_paise"]),
                ])
        elif report_type == "settlement_results":
            ws.append([
                "Merchant ID", "Gateway", "Settlement Batch", "Batch Date", "Due Date",
                "Bank Posting Date", "Primary Status", "Reason Flags",
                "Expected Bank Credit", "Actual Bank Deposit", "Bank Variance"
            ])
            for s in bundle["settlements"]:
                ws.append([
                    sanitize_spreadsheet_text(s["merchant_id"]),
                    sanitize_spreadsheet_text(s["gateway"]),
                    sanitize_spreadsheet_text(s["settlement_batch_display"]),
                    str(s["batch_payment_date"] or ""),
                    str(s["settlement_due_date"] or ""),
                    str(s["bank_posting_date"] or ""),
                    s["primary_status"],
                    sanitize_spreadsheet_text(",".join(s.get("reason_flags") or [])),
                    _paise_num(s["expected_bank_credit_paise"]),
                    _paise_num(s["actual_bank_deposit_paise"]),
                    _paise_num(s["bank_variance_paise"]),
                ])
        elif report_type == "exceptions":
            ws.append([
                "Exception ID", "Level", "Merchant ID", "Gateway", "Reference",
                "Code", "Review Status", "Age (Days)", "Signed Variance", "Exposure",
                "Reason Summary", "Recommendation", "Latest Reason", "Latest Note"
            ])
            for e in bundle["exceptions"]:
                ws.append([
                    str(e["id"]),
                    e["level"],
                    sanitize_spreadsheet_text(e["merchant_id"]),
                    sanitize_spreadsheet_text(e["gateway"]),
                    sanitize_spreadsheet_text(e["reference_key"]),
                    e["exception_code"],
                    e["review_status"],
                    e["age_days"],
                    _paise_num(e["signed_variance_paise"]),
                    _paise_num(e["exposure_paise"]),
                    sanitize_spreadsheet_text(e["reason_summary"]),
                    sanitize_spreadsheet_text(e["recommendation"]),
                    sanitize_spreadsheet_text(e.get("latest_reason") or ""),
                    sanitize_spreadsheet_text(e.get("latest_note") or ""),
                ])
        else:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported XLSX report type.")

        for cell in ws[1]:
            cell.fill = navy_fill
            cell.font = header_font
        ws.freeze_panes = "A2"
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col[:80]), default=12)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_len + 4, 14), 45)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
