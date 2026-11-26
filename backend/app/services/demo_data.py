"""Deterministic synthetic dataset generator for demo, benchmark (100k+), and custom profiles."""

import csv
import io
import random
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Tuple


LEDGER_HEADERS = [
    "source_entry_id",
    "merchant_id",
    "gateway",
    "payment_reference",
    "payment_date",
    "payment_channel",
    "gross_amount",
    "refund_amount",
    "currency",
]

GATEWAY_HEADERS = [
    "source_entry_id",
    "merchant_id",
    "gateway",
    "payment_reference",
    "payment_date",
    "settlement_batch_id",
    "gross_amount",
    "fee_amount",
    "refund_amount",
    "adjustment_amount",
    "currency",
]

BANK_HEADERS = [
    "bank_entry_id",
    "merchant_id",
    "gateway",
    "settlement_batch_id",
    "bank_reference",
    "posting_date",
    "deposit_amount",
    "currency",
]


def _rows_to_csv(headers: List[str], rows: List[List[object]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return buf.getvalue()


def _fmt_paise(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    return f"{sign}{abs_p // 100}.{abs_p % 100:02d}"


def build_demo_rows() -> Dict[str, List[List[object]]]:
    """Build deterministic synthetic demo dataset covering all reconciliation scenarios.

    Includes the exact hero shortfall scenario:
      2 payments totaling ₹1,000.00 (₹600 + ₹400), reported fee ₹20.00, refund ₹100.00,
      expected bank credit ₹880.00, actual bank deposit ₹875.00 -> -₹5.00 shortfall.
    """
    ledger_rows: List[List[object]] = []
    gateway_rows: List[List[object]] = []
    bank_rows: List[List[object]] = []
    late_bank_rows: List[List[object]] = []

    # 1. Hero ₹5 Shortfall Case (BATCH-RZP-20261110-01)
    ledger_rows.extend([
        ["LED-HERO-001", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1001", "2026-11-10", "UPI", "600.00", "0.00", "INR"],
        ["LED-HERO-002", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1002", "2026-11-10", "CARD", "400.00", "100.00", "INR"],
    ])
    gateway_rows.extend([
        ["GW-HERO-001", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1001", "2026-11-10", "BATCH-RZP-20261110-01", "600.00", "12.00", "0.00", "0.00", "INR"],
        ["GW-HERO-002", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1002", "2026-11-10", "BATCH-RZP-20261110-01", "400.00", "8.00", "100.00", "0.00", "INR"],
    ])
    # Expected = 1000 - 20 - 100 + 0 = 880.00; Bank deposits 875.00 -> -5.00 shortfall!
    bank_rows.append(
        ["BNK-HERO-001", "M_RETAIL_01", "RAZORPAY", "BATCH-RZP-20261110-01", "UTR-RZP-88001", "2026-11-11", "875.00", "INR"]
    )

    # 2. Clean On-Time Matches across Razorpay (with bank_reference mapping when settlement_batch_id is blank!)
    ledger_rows.extend([
        ["LED-CLN-003", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1003", "2026-11-10", "UPI", "1250.00", "0.00", "INR"],
        ["LED-CLN-004", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1004", "2026-11-10", "UPI", "750.00", "0.00", "INR"],
        ["LED-CLN-005", "M_RETAIL_01", "CASHFREE", "CF-PAY-1005", "2026-11-06", "UPI", "2000.00", "0.00", "INR"],
        ["LED-CLN-006", "M_RETAIL_02", "PAYU", "PAYU-PAY-1006", "2026-11-10", "UPI", "1800.00", "0.00", "INR"],
        ["LED-CLN-007", "M_RETAIL_02", "RAZORPAY", "RZP-PAY-1007", "2026-11-11", "CARD", "3200.00", "0.00", "INR"],
        ["LED-CLN-008", "M_RETAIL_01", "CASHFREE", "CF-PAY-1008", "2026-11-11", "UPI", "950.00", "0.00", "INR"],
    ])
    gateway_rows.extend([
        ["GW-CLN-003", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1003", "2026-11-10", "BATCH-RZP-20261110-02", "1250.00", "25.00", "0.00", "0.00", "INR"],
        ["GW-CLN-004", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-1004", "2026-11-10", "BATCH-RZP-20261110-02", "750.00", "15.00", "0.00", "0.00", "INR"],
        ["GW-CLN-005", "M_RETAIL_01", "CASHFREE", "CF-PAY-1005", "2026-11-06", "BATCH-CF-20261106-01", "2000.00", "40.00", "0.00", "0.00", "INR"],
        ["GW-CLN-006", "M_RETAIL_02", "PAYU", "PAYU-PAY-1006", "2026-11-10", "BATCH-PAYU-20261110-01", "1800.00", "36.00", "0.00", "0.00", "INR"],
        ["GW-CLN-007", "M_RETAIL_02", "RAZORPAY", "RZP-PAY-1007", "2026-11-11", "BATCH-RZP-20261111-01", "3200.00", "64.00", "0.00", "0.00", "INR"],
        ["GW-CLN-008", "M_RETAIL_01", "CASHFREE", "CF-PAY-1008", "2026-11-11", "BATCH-CF-20261111-01", "950.00", "19.00", "0.00", "0.00", "INR"],
    ])
    bank_rows.extend([
        # Explicit bank_reference mapping: blank settlement_batch_id mapped from NEFT-BATCH-RZP-20261110-02
        ["BNK-CLN-002", "M_RETAIL_01", "RAZORPAY", "", "NEFT-BATCH-RZP-20261110-02", "2026-11-12", "1960.00", "INR"],
        # Holiday calendar check: 2026-11-06 (Fri) + 2 business days skipping Sat/Sun & Nov 8 -> due 2026-11-10
        ["BNK-CLN-003", "M_RETAIL_01", "CASHFREE", "BATCH-CF-20261106-01", "UTR-CF-0601", "2026-11-10", "1960.00", "INR"],
        ["BNK-CLN-004", "M_RETAIL_02", "PAYU", "BATCH-PAYU-20261110-01", "UTR-PAYU-1001", "2026-11-12", "1764.00", "INR"],
        ["BNK-CLN-005", "M_RETAIL_02", "RAZORPAY", "BATCH-RZP-20261111-01", "UTR-RZP-1101", "2026-11-12", "3136.00", "INR"],
        ["BNK-CLN-006", "M_RETAIL_01", "CASHFREE", "BATCH-CF-20261111-01", "UTR-CF-1101", "2026-11-12", "931.00", "INR"],
    ])

    # 3. Fee Leakage Case (CASHFREE CARD charged 250 bps = ₹62.50 vs contracted 200 bps = ₹50.00 -> ₹12.50 overcharge)
    # Note: Bank deposits exact reported net (2500 - 62.50 = 2437.50) so Level B is MATCHED (no double counting!).
    ledger_rows.append(
        ["LED-FEE-010", "M_RETAIL_01", "CASHFREE", "CF-PAY-2001", "2026-11-10", "CARD", "2500.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-FEE-010", "M_RETAIL_01", "CASHFREE", "CF-PAY-2001", "2026-11-10", "BATCH-CF-20261110-02", "2500.00", "62.50", "0.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-FEE-010", "M_RETAIL_01", "CASHFREE", "BATCH-CF-20261110-02", "UTR-CF-2001", "2026-11-11", "2437.50", "INR"]
    )

    # 4. Refund Mismatch Case (Ledger refund ₹0.00 vs Gateway refund ₹150.00)
    ledger_rows.append(
        ["LED-REF-011", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-2002", "2026-11-10", "UPI", "1200.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-REF-011", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-2002", "2026-11-10", "BATCH-RZP-20261110-03", "1200.00", "24.00", "150.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-REF-011", "M_RETAIL_01", "RAZORPAY", "BATCH-RZP-20261110-03", "UTR-RZP-2002", "2026-11-11", "1026.00", "INR"]
    )

    # 5. Amount Mismatch Case (Ledger gross ₹950.00 vs Gateway gross ₹900.00)
    ledger_rows.append(
        ["LED-AMT-012", "M_RETAIL_01", "PAYU", "PAYU-PAY-2003", "2026-11-10", "CARD", "950.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-AMT-012", "M_RETAIL_01", "PAYU", "PAYU-PAY-2003", "2026-11-10", "BATCH-PAYU-20261110-03", "900.00", "18.00", "0.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-AMT-012", "M_RETAIL_01", "PAYU", "BATCH-PAYU-20261110-03", "UTR-PAYU-2003", "2026-11-11", "882.00", "INR"]
    )

    # 6. Signed Chargeback / Adjustment Deduction (-₹250.00) -> cleanly accounted in expected bank credit!
    ledger_rows.append(
        ["LED-ADJ-013", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-2004", "2026-11-10", "CARD", "1500.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-ADJ-013", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-2004", "2026-11-10", "BATCH-RZP-20261110-04", "1500.00", "30.00", "0.00", "-250.00", "INR"]
    )
    bank_rows.append(
        ["BNK-ADJ-013", "M_RETAIL_01", "RAZORPAY", "BATCH-RZP-20261110-04", "UTR-RZP-2004", "2026-11-12", "1220.00", "INR"]
    )

    # 7. Amount-Match Trap (Identical ₹500.00 amounts, DIFFERENT refs) -> MISSING_IN_GATEWAY + MISSING_IN_LEDGER
    ledger_rows.append(
        ["LED-TRAP-014", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-3001", "2026-11-10", "UPI", "500.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-TRAP-015", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-3002", "2026-11-10", "BATCH-RZP-20261110-05", "500.00", "10.00", "0.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-TRAP-015", "M_RETAIL_01", "RAZORPAY", "BATCH-RZP-20261110-05", "UTR-RZP-3002", "2026-11-12", "490.00", "INR"]
    )

    # 8. Ambiguous Duplicate Payment Reference (2 distinct source IDs sharing PAYU-DUP-4001) -> AMBIGUOUS_DUPLICATE + AMBIGUOUS_BATCH
    ledger_rows.extend([
        ["LED-DUP-016", "M_RETAIL_01", "PAYU", "PAYU-DUP-4001", "2026-11-10", "UPI", "800.00", "0.00", "INR"],
        ["LED-DUP-017", "M_RETAIL_01", "PAYU", "PAYU-DUP-4001", "2026-11-10", "UPI", "800.00", "0.00", "INR"],
    ])
    gateway_rows.append(
        ["GW-DUP-016", "M_RETAIL_01", "PAYU", "PAYU-DUP-4001", "2026-11-10", "BATCH-PAYU-20261110-02", "800.00", "16.00", "0.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-DUP-016", "M_RETAIL_01", "PAYU", "BATCH-PAYU-20261110-02", "UTR-PAYU-4001", "2026-11-12", "784.00", "INR"]
    )

    # 9. Duplicate Bank Deposit (BATCH-CF-20261110-03 credited twice in bank) -> DUPLICATE_DEPOSIT
    ledger_rows.append(
        ["LED-DBK-018", "M_RETAIL_01", "CASHFREE", "CF-PAY-5001", "2026-11-10", "UPI", "1000.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-DBK-018", "M_RETAIL_01", "CASHFREE", "CF-PAY-5001", "2026-11-10", "BATCH-CF-20261110-03", "1000.00", "20.00", "0.00", "0.00", "INR"]
    )
    bank_rows.extend([
        ["BNK-DBK-018A", "M_RETAIL_01", "CASHFREE", "BATCH-CF-20261110-03", "UTR-CF-5001A", "2026-11-11", "980.00", "INR"],
        ["BNK-DBK-018B", "M_RETAIL_01", "CASHFREE", "BATCH-CF-20261110-03", "UTR-CF-5001B", "2026-11-11", "980.00", "INR"],
    ])

    # 10. Bank-Only Deposit -> BANK_ONLY_CREDIT
    bank_rows.append(
        ["BNK-ONLY-019", "M_RETAIL_02", "CASHFREE", "BATCH-UNKNOWN-99", "UTR-CF-9999", "2026-11-11", "740.00", "INR"]
    )

    # 11. Missing in Bank (Past Due: 2026-11-09 + 2 bdays = 2026-11-11 < as_of 2026-11-12) -> MISSING_IN_BANK
    ledger_rows.append(
        ["LED-MIS-020", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-6001", "2026-11-09", "CARD", "2200.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-MIS-020", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-6001", "2026-11-09", "BATCH-RZP-20261109-99", "2200.00", "44.00", "0.00", "0.00", "INR"]
    )

    # 12. Late + Short Deposit (2026-11-09 -> due 2026-11-11, posted 2026-11-12, expected 1960.00, deposited 1945.00)
    ledger_rows.append(
        ["LED-LS-021", "M_RETAIL_02", "PAYU", "PAYU-PAY-6002", "2026-11-09", "CARD", "2000.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-LS-021", "M_RETAIL_02", "PAYU", "PAYU-PAY-6002", "2026-11-09", "BATCH-PAYU-20261109-LS", "2000.00", "40.00", "0.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-LS-021", "M_RETAIL_02", "PAYU", "BATCH-PAYU-20261109-LS", "UTR-PAYU-6002", "2026-11-12", "1945.00", "INR"]
    )

    # 13. Pending Settlement (2026-11-11 + 2 bdays = 2026-11-13 >= as_of 2026-11-12) -> PENDING in Run 1!
    # Arrives in late_bank_rows on 2026-11-16 -> MATCHED_LATE in Run 2!
    ledger_rows.append(
        ["LED-PND-022", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-7001", "2026-11-11", "UPI", "1600.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-PND-022", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-7001", "2026-11-11", "BATCH-RZP-20261111-LATE", "1600.00", "32.00", "0.00", "0.00", "INR"]
    )
    late_bank_rows.append(
        ["BNK-LATE-022", "M_RETAIL_01", "RAZORPAY", "BATCH-RZP-20261111-LATE", "UTR-RZP-7001", "2026-11-16", "1568.00", "INR"]
    )

    # 14. Over-settlement case (expected 980.00, bank credited 995.00 -> +15.00 OVER_SETTLEMENT)
    ledger_rows.append(
        ["LED-OVR-023", "M_RETAIL_02", "CASHFREE", "CF-PAY-8001", "2026-11-10", "UPI", "1000.00", "0.00", "INR"]
    )
    gateway_rows.append(
        ["GW-OVR-023", "M_RETAIL_02", "CASHFREE", "CF-PAY-8001", "2026-11-10", "BATCH-CF-20261110-08", "1000.00", "20.00", "0.00", "0.00", "INR"]
    )
    bank_rows.append(
        ["BNK-OVR-023", "M_RETAIL_02", "CASHFREE", "BATCH-CF-20261110-08", "UTR-CF-8001", "2026-11-11", "995.00", "INR"]
    )

    return {
        "payments_ledger": ledger_rows,
        "gateway_settlements": gateway_rows,
        "bank_statements": bank_rows,
        "bank_statements_late_arrival": late_bank_rows,
    }


def generate_demo_csvs() -> Dict[str, str]:
    """Return CSV strings for the synthetic demo dataset."""
    rows = build_demo_rows()
    return {
        "payments_ledger": _rows_to_csv(LEDGER_HEADERS, rows["payments_ledger"]),
        "gateway_settlements": _rows_to_csv(GATEWAY_HEADERS, rows["gateway_settlements"]),
        "bank_statements": _rows_to_csv(BANK_HEADERS, rows["bank_statements"]),
        "bank_statements_late_arrival": _rows_to_csv(BANK_HEADERS, rows["bank_statements_late_arrival"]),
    }


def generate_template_csv(source_type: str) -> Tuple[str, str]:
    """Return (filename, CSV template content) with one sample row for a feed type."""
    if source_type == "payments_ledger":
        return (
            "payments_ledger_template.csv",
            _rows_to_csv(
                LEDGER_HEADERS,
                [["LED-SAMPLE-001", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-0001", "2026-11-10", "UPI", "1000.00", "0.00", "INR"]],
            ),
        )
    if source_type == "gateway_settlements":
        return (
            "gateway_settlements_template.csv",
            _rows_to_csv(
                GATEWAY_HEADERS,
                [["GW-SAMPLE-001", "M_RETAIL_01", "RAZORPAY", "RZP-PAY-0001", "2026-11-10", "BATCH-RZP-20261110-01", "1000.00", "20.00", "0.00", "0.00", "INR"]],
            ),
        )
    if source_type == "bank_statements":
        return (
            "bank_statements_template.csv",
            _rows_to_csv(
                BANK_HEADERS,
                [["BNK-SAMPLE-001", "M_RETAIL_01", "RAZORPAY", "BATCH-RZP-20261110-01", "UTR-RZP-0001", "2026-11-11", "980.00", "INR"]],
            ),
        )
    raise ValueError(f"Unsupported source_type: {source_type}")


def generate_benchmark_rows(num_payments: int = 100_000, seed: int = 42) -> Dict[str, List[List[object]]]:
    """Deterministic generator for 100,000+ row SQL benchmark and load tests."""
    rng = random.Random(seed)
    gateways = ("RAZORPAY", "CASHFREE", "PAYU")
    merchants = ("M_RETAIL_01", "M_RETAIL_02", "M_RETAIL_03", "M_RETAIL_04")
    channels = ("UPI", "CARD")
    start_date = date(2026, 10, 1)

    ledger_rows: List[List[object]] = []
    gateway_rows: List[List[object]] = []
    batch_totals: Dict[Tuple[str, str, str, date], int] = {}

    for idx in range(1, num_payments + 1):
        gw = gateways[idx % len(gateways)]
        merchant = merchants[idx % len(merchants)]
        ch = channels[idx % len(channels)]
        pay_date = start_date + timedelta(days=(idx // 2500))
        batch_seq = (idx - 1) // 50 + 1
        batch_id = f"BATCH-{gw[:3]}-{pay_date.strftime('%Y%m%d')}-{batch_seq:04d}"
        ref = f"{gw[:3]}-BM-{idx:07d}"

        gross_paise = rng.randint(150, 8000) * 100
        refund_paise = 10000 if (idx % 47 == 0 and gross_paise > 20000) else 0
        expected_fee = (gross_paise * 200 + 5000) // 10000
        # Inject realistic fee leakage on ~2% of records, shortfall on ~1% of batches
        actual_fee = expected_fee + 1500 if (idx % 53 == 0) else expected_fee
        adj_paise = -5000 if (idx % 199 == 0) else 0

        ledger_rows.append([
            f"LED-BM-{idx:07d}",
            merchant,
            gw,
            ref,
            pay_date.isoformat(),
            ch,
            _fmt_paise(gross_paise),
            _fmt_paise(refund_paise),
            "INR",
        ])

        # Skip 0.5% from gateway to simulate missing_in_gateway
        if idx % 200 == 0:
            continue

        gateway_rows.append([
            f"GW-BM-{idx:07d}",
            merchant,
            gw,
            ref,
            pay_date.isoformat(),
            batch_id,
            _fmt_paise(gross_paise),
            _fmt_paise(actual_fee),
            _fmt_paise(refund_paise),
            _fmt_paise(adj_paise),
            "INR",
        ])

        bkey = (merchant, gw, batch_id, pay_date)
        batch_totals[bkey] = batch_totals.get(bkey, 0) + (gross_paise - actual_fee - refund_paise + adj_paise)

    bank_rows: List[List[object]] = []
    for b_idx, ((merchant, gw, batch_id, pay_date), exp_credit) in enumerate(batch_totals.items(), start=1):
        if b_idx % 120 == 0:
            continue
        deposit = exp_credit - 500 if (b_idx % 80 == 0) else exp_credit
        post_date = pay_date + timedelta(days=2)
        bank_rows.append([
            f"BNK-BM-{b_idx:06d}",
            merchant,
            gw,
            batch_id,
            f"UTR-BM-{b_idx:06d}",
            post_date.isoformat(),
            _fmt_paise(deposit),
            "INR",
        ])

    return {
        "payments_ledger": ledger_rows,
        "gateway_settlements": gateway_rows,
        "bank_statements": bank_rows,
    }
