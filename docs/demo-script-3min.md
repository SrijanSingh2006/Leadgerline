# Three-Minute Interview Demo Script (Ledgerline)

> **Setup before demo:** Ensure the app is running at `http://localhost:8000` (all demo records are clearly labeled **synthetic**). Keep Mailpit open on `http://localhost:8025` if demonstrating password reset, and open `excel/Ledgerline_Control_Workbook.xlsx` alongside the browser.

---

### Minute 0:00–0:45 — Problem Framing & Tracing the ₹5 Shortfall on the Dashboard
1. Open the **Overview Dashboard** after signing in and loading synthetic demo data + running As-Of `2026-11-12`.
2. Point out the core retailer question at the top: *"We collected payments through UPI and cards. Did we receive the correct amount in the bank, and can Finance explain every difference?"*
3. Highlight the **Finance Reconciliation Bridge**: Level A fee leakage (`+₹12.50` on `CF-PAY-2001`) is separated from Level B bank variance (`SHORT_SETTLEMENT`, `OVER_SETTLEMENT`, etc.) — **zero double-counting**.
4. Click into **Payments & Settlements → Level B — Batch Settlements**, find **`BATCH-RZP-20261110-01`**, and click **Trace**.
   - Show the **exact SQL math**:
     - Constituent payments: `RZP-PAY-1001` (`₹600.00` UPI) + `RZP-PAY-1002` (`₹400.00` CARD) = **`₹1,000.00` gross**
     - Reported fees: `₹12.00 + ₹8.00 = ₹20.00` (contracted `200 bps` under Rule `v1`)
     - Reported refunds: `₹100.00`
     - Expected Bank Credit: `₹1,000.00 − ₹20.00 − ₹100.00 = ₹880.00`
     - Bank Statement (`BNK-HERO-001`): **`₹875.00`** → **`-₹5.00` shortfall**.

### Minute 0:45–1:30 — SQL Stored Procedure, Exception Audit Trigger & Excel Tie-Out
1. Explain how clicking **Run Reconciliation** invokes PL/pgSQL **`CALL run_reconciliation(...)`** using CTEs, `FULL OUTER JOIN`, `COUNT(*) OVER`, `ROW_NUMBER() OVER`, and `fn_add_business_days`.
2. Open **Exception Queue**, select `BATCH-RZP-20261110-01`, enter a mandatory reason, and click **Resolve Exception** — point out that:
   - PostgreSQL trigger `trg_exception_status_audit` automatically logs actor, old status, new status, timestamp, and reason in `exception_audit_events`.
   - The underlying **`-₹5.00` calculated variance remains immutable**.
3. Open **Reports & Excel** (or `excel/Ledgerline_Control_Workbook.xlsx`): show `Executive_Control` tie-out (`PASS`), `Settlement_Recon` (`=H2-I2-J2+K2`, `SUMIFS`, conditional formatting highlighting `-₹5.00`), and `Payment_Recon` (`XLOOKUP` + `SUMIFS`).

### Minute 1:30–2:20 — Rule Replay Simulation (Zero Mutation Guarantee)
1. Navigate to **Rules & Replay**. Show rule precedence (`Merchant+Gateway+Channel > Gateway+Channel > Gateway > Workspace Default`).
2. Edit `CASHFREE / CARD` from `200 bps` to **`250 bps`** in the draft editor and click **Run Rule Replay Preview**.
3. Show that `CF-PAY-2001` transitions **`FEE_VARIANCE → MATCHED`**, reducing fee exception exposure by `₹12.50` — while the simulator runs inside a **rolled-back PostgreSQL transaction**, leaving active Rule `v1` and Run #1 untouched until an analyst explicitly clicks **Save as New Rule Version**.

### Minute 2:20–3:00 — Pending Window vs. Late Bank Statement Arrival
1. Point out **`BATCH-RZP-20261111-LATE`** (`payment_date = 2026-11-11`, T+2 due `2026-11-13`): in Run #1 (`as_of_date = 2026-11-12`), it sits cleanly in **Pending Within Window**, NOT as a false missing break.
2. Upload `bank_statements_late_arrival.csv` (posted `2026-11-16`) via **Data Imports**, trigger Run #2 As-Of `2026-11-16` in **Runs & Automation**:
   - Run #2 transitions the batch to **`MATCHED_LATE`** with secondary flag `LATE_DEPOSIT`.
   - Switch back to Run #1 on the Overview selector: Run #1 still preserves its historical **`PENDING`** snapshot.
