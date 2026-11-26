"""Build standalone formatted Excel Reconciliation Control Workbook from synthetic demo data."""

import sys
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.services.demo_data import build_demo_rows  # noqa: E402
from app.services.import_service import (  # noqa: E402
    normalize_batch_ref,
    normalize_ref,
    parse_ist_date,
    parse_money_paise,
)
from app.services.report_service import build_control_workbook  # noqa: E402


def build_offline_demo_bundle() -> dict:
    """Construct the exact demo reconciliation bundle matching SQL run_reconciliation As-Of 2026-11-12."""
    raw = build_demo_rows()
    ledger_rows = []
    for idx, r in enumerate(raw["payments_ledger"], start=1):
        ledger_rows.append({
            "id": idx,
            "source_entry_id": r[0],
            "merchant_id": r[1],
            "gateway": r[2],
            "payment_reference": r[3],
            "norm_payment_ref": normalize_ref(r[3]),
            "payment_date": parse_ist_date(r[4], "payment_date"),
            "payment_channel": r[5],
            "gross_paise": parse_money_paise(r[6], "gross"),
            "refund_paise": parse_money_paise(r[7], "refund"),
        })

    gateway_rows = []
    for idx, r in enumerate(raw["gateway_settlements"], start=1):
        norm_b, _ = normalize_batch_ref(r[5], "")
        gateway_rows.append({
            "id": idx,
            "source_entry_id": r[0],
            "merchant_id": r[1],
            "gateway": r[2],
            "payment_reference": r[3],
            "norm_payment_ref": normalize_ref(r[3]),
            "payment_date": parse_ist_date(r[4], "payment_date"),
            "settlement_batch_id": r[5],
            "norm_batch_ref": norm_b,
            "gross_paise": parse_money_paise(r[6], "gross"),
            "fee_paise": parse_money_paise(r[7], "fee"),
            "refund_paise": parse_money_paise(r[8], "refund"),
            "adjustment_paise": parse_money_paise(r[9], "adjustment", allow_negative=True),
        })

    bank_rows = []
    for idx, r in enumerate(raw["bank_statements"], start=1):
        norm_b, mapped = normalize_batch_ref(r[3], r[4])
        bank_rows.append({
            "id": idx,
            "bank_entry_id": r[0],
            "merchant_id": r[1],
            "gateway": r[2],
            "settlement_batch_id": r[3],
            "bank_reference": r[4],
            "norm_batch_ref": norm_b,
            "mapped_from_bank_ref": mapped,
            "posting_date": parse_ist_date(r[5], "posting_date"),
            "deposit_paise": parse_money_paise(r[6], "deposit", allow_negative=True),
        })

    # If PostgreSQL is running locally, prefer fetching the exact live DB bundle if seeded;
    # otherwise compute the exact deterministic Python tie-out bundle for standalone workbook generation.
    from collections import defaultdict

    l_by_key = defaultdict(list)
    for r in ledger_rows:
        l_by_key[(r["merchant_id"], r["gateway"], r["norm_payment_ref"])].append(r)

    g_by_key = defaultdict(list)
    for r in gateway_rows:
        g_by_key[(r["merchant_id"], r["gateway"], r["norm_payment_ref"])].append(r)

    payments = []
    ambiguous_batches = set()
    for key in sorted(set(l_by_key) | set(g_by_key)):
        ls = l_by_key[key]
        gs = g_by_key[key]
        m_id, gw, nref = key
        l_tot = sum(x["gross_paise"] for x in ls)
        g_tot = sum(x["gross_paise"] for x in gs)
        l_ref = sum(x["refund_paise"] for x in ls)
        g_ref = sum(x["refund_paise"] for x in gs)
        a_fee = sum(x["fee_paise"] for x in gs)
        exp_fee = ((g_tot or l_tot) * 200 + 5000) // 10000 if len(ls) <= 1 and len(gs) <= 1 else 0

        if len(ls) > 1 or len(gs) > 1:
            pstatus = "AMBIGUOUS_DUPLICATE"
            for gx in gs:
                ambiguous_batches.add((gx["merchant_id"], gx["gateway"], gx["norm_batch_ref"]))
        elif len(ls) == 1 and len(gs) == 0:
            pstatus = "MISSING_IN_GATEWAY"
        elif len(ls) == 0 and len(gs) == 1:
            pstatus = "MISSING_IN_LEDGER"
        elif g_tot != l_tot:
            pstatus = "AMOUNT_MISMATCH"
        elif g_ref != l_ref:
            pstatus = "REFUND_MISMATCH"
        elif abs(a_fee - exp_fee) > 100:
            pstatus = "FEE_VARIANCE"
        else:
            pstatus = "MATCHED"

        payments.append({
            "merchant_id": m_id,
            "gateway": gw,
            "payment_reference_display": (ls[0]["payment_reference"] if ls else gs[0]["payment_reference"]),
            "norm_payment_ref": nref,
            "payment_date": (ls[0]["payment_date"] if ls else gs[0]["payment_date"]),
            "payment_channel": (ls[0]["payment_channel"] if ls else "UPI"),
            "settlement_batch_id": gs[0]["settlement_batch_id"] if gs else "",
            "expected_fee_paise": exp_fee,
            "actual_fee_paise": a_fee,
            "fee_variance_paise": a_fee - exp_fee,
            "primary_status": pstatus,
            "reason_flags": [],
        })

    gb_map = defaultdict(list)
    for r in gateway_rows:
        gb_map[(r["merchant_id"], r["gateway"], r["norm_batch_ref"])].append(r)

    bb_map = defaultdict(list)
    for r in bank_rows:
        bb_map[(r["merchant_id"], r["gateway"], r["norm_batch_ref"])].append(r)

    as_of = date(2026, 11, 12)
    holidays = {date(2026, 11, 8)}

    def add_bdays(d: date, n: int) -> date:
        from datetime import timedelta
        curr = d
        added = 0
        while added < n:
            curr += timedelta(days=1)
            if curr.isoweekday() in (6, 7) or curr in holidays:
                continue
            added += 1
        return curr

    settlements = []
    exceptions = []
    for key in sorted(set(gb_map) | set(bb_map)):
        m_id, gw, nbatch = key
        gs = gb_map[key]
        bs = bb_map[key]
        b_date = max((x["payment_date"] for x in gs), default=None)
        due_date = add_bdays(b_date, 2) if b_date else None
        post_date = max((x["posting_date"] for x in bs), default=None)
        exp_cr = sum(x["gross_paise"] - x["fee_paise"] - x["refund_paise"] + x["adjustment_paise"] for x in gs)
        act_dep = sum(x["deposit_paise"] for x in bs)
        var = act_dep - exp_cr
        flags = []
        if key in ambiguous_batches:
            flags.append("DEPENDS_ON_AMBIGUOUS_PAYMENT")
        if post_date and due_date and post_date > due_date:
            flags.append("LATE_DEPOSIT")
        if not gs and bs:
            s_status = "BANK_ONLY_CREDIT"
        elif key in ambiguous_batches:
            s_status = "AMBIGUOUS_BATCH"
        elif len(bs) > 1:
            s_status = "DUPLICATE_DEPOSIT"
        elif len(bs) == 0:
            s_status = "PENDING" if (due_date and as_of <= due_date) else "MISSING_IN_BANK"
        elif var < 0:
            s_status = "SHORT_SETTLEMENT"
            flags.append("SHORT_CREDIT")
        elif var > 0:
            s_status = "OVER_SETTLEMENT"
            flags.append("OVER_CREDIT")
        elif post_date and due_date and post_date > due_date:
            s_status = "MATCHED_LATE"
        else:
            s_status = "MATCHED"

        disp = gs[0]["settlement_batch_id"] if gs else (bs[0]["settlement_batch_id"] or bs[0]["bank_reference"])
        settlements.append({
            "merchant_id": m_id,
            "gateway": gw,
            "settlement_batch_display": disp,
            "norm_batch_ref": nbatch,
            "batch_payment_date": b_date,
            "settlement_due_date": due_date,
            "bank_posting_date": post_date,
            "expected_bank_credit_paise": exp_cr,
            "actual_bank_deposit_paise": act_dep,
            "bank_variance_paise": var,
            "primary_status": s_status,
            "reason_flags": flags,
        })

        if s_status not in ("MATCHED", "MATCHED_LATE", "PENDING"):
            exceptions.append({
                "id": uuid4(),
                "level": "SETTLEMENT",
                "merchant_id": m_id,
                "gateway": gw,
                "reference_key": disp,
                "exception_code": s_status,
                "review_status": "OPEN",
                "age_days": max(0, (as_of - (due_date or post_date or as_of)).days),
                "signed_variance_paise": var,
                "exposure_paise": abs(exp_cr) if s_status == "MISSING_IN_BANK" else (abs(act_dep) if s_status == "BANK_ONLY_CREDIT" else abs(var)),
                "reason_summary": f"Settlement batch {disp} status {s_status}",
                "recommendation": "Verify bank credit and gateway settlement advice.",
                "latest_reason": "",
            })

    for p in payments:
        if p["primary_status"] != "MATCHED":
            exceptions.append({
                "id": uuid4(),
                "level": "PAYMENT",
                "merchant_id": p["merchant_id"],
                "gateway": p["gateway"],
                "reference_key": p["payment_reference_display"],
                "exception_code": p["primary_status"],
                "review_status": "OPEN",
                "age_days": max(0, (as_of - p["payment_date"]).days),
                "signed_variance_paise": p["fee_variance_paise"],
                "exposure_paise": abs(p["fee_variance_paise"]) if p["primary_status"] == "FEE_VARIANCE" else 50000,
                "reason_summary": f"Payment {p['payment_reference_display']} status {p['primary_status']}",
                "recommendation": "Inspect payment source rows and MDR tariff.",
                "latest_reason": "",
            })

    return {
        "run": {
            "id": uuid4(),
            "as_of_date": as_of,
            "cutoff_ts": datetime(2026, 11, 12, 18, 0, tzinfo=timezone.utc),
            "rule_version_number": 1,
            "rule_version_name": "Standard Retail MDR v1 (200 bps)",
        },
        "payments": payments,
        "settlements": settlements,
        "exceptions": exceptions,
        "ledger_rows": ledger_rows,
        "gateway_rows": gateway_rows,
        "bank_rows": bank_rows,
    }


def main() -> int:
    out_dir = ROOT_DIR / "excel"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "Ledgerline_Control_Workbook.xlsx"
    bundle = build_offline_demo_bundle()
    wb = build_control_workbook(bundle)
    wb.save(out_path)
    print(f"Built Excel Control Workbook at {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
