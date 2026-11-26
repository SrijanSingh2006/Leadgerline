# Ledgerline Excel Control Workbook, Power Query & PivotTable Setup

## 1. Control Workbook Structure (`Ledgerline_Control_Workbook.xlsx`)

Generated deterministically by `scripts/build_excel_workbook.py` (and exported live per reconciliation run from the Ledgerline web app via `/reports`). All figures are **synthetic INR** amounts.

| Sheet | Excel Table | Purpose & Key Formulas |
| --- | --- | --- |
| `Executive_Control` | Formula Matrix | Independent tie-out (`PASS`/`CHECK`) verifying `Source Totals == Recon Totals`, plus a formula-driven **Gateway Exposure & Settlement Matrix** (`COUNTIF`, `SUMIF`, `COUNTIFS`, `SUMIFS`). |
| `Payments_Ledger` | `tbl_payments_ledger` | Source Feed 1 (Internal Ledger) with normalized `norm_payment_ref`. |
| `Gateway_Settlements` | `tbl_gateway_settlements` | Source Feed 2 (Gateway Detail) with signed `adjustment_amount` and `norm_batch_ref`. |
| `Bank_Statements` | `tbl_bank_statements` | Source Feed 3 (Bank Credits) including `bank_reference` mapped rows. |
| `Payment_Recon` | `tbl_payment_recon` | Uses `_xlfn.XLOOKUP` (displayed as `XLOOKUP` in Excel 365/2021+) for channel lookup, `SUMIFS` for ledger vs gateway rollups, variance formulas, and conditional formatting on mismatches/fee overcharges. |
| `Settlement_Recon` | `tbl_settlement_recon` | Uses `SUMIFS` across gateway & bank feeds, computes `=H2-I2-J2+K2` (`GW Gross - GW Fee - GW Refund + Adj`), and flags negative `bank_variance` (such as the **-₹5.00** shortfall on `BATCH-RZP-20261110-01`) via conditional formatting. |
| `Exceptions_Register` | `tbl_exceptions` | Actionable Level A + Level B exception queue with conditional formatting (`OPEN` red, `RESOLVED` green). |

## 2. Expected Sample Control Totals (Synthetic Demo Dataset, As-Of 2026-11-12)

Verified directly against `scripts/build_excel_workbook.py` and PostgreSQL `run_reconciliation`:

- **Internal Ledger Gross (`SUM(Payments_Ledger!H2:H22)`)**: `₹27,000.00` (21 source ledger rows -> 20 payment keys including 1 duplicate ref pair)
- **Gateway Settlement Gross (`SUM(Gateway_Settlements!I2:I21)`)**: `₹26,150.00` (20 source gateway rows)
- **Gateway Reported Fees (`SUM(Gateway_Settlements!J2:J21)`)**: `₹535.50`
- **Bank Statement Deposits (`SUM(Bank_Statements!H2:H19)`)**: `₹23,105.50` (18 bank statement rows)
- **Payment Recon Keys (`Payment_Recon`)**: `20` rows
- **Settlement Recon Batches (`Settlement_Recon`)**: `18` batches
- **Exceptions Register (`Exceptions_Register`)**: `13` open exceptions (`Executive_Control` tie-out checks all evaluate to `PASS`)

## 3. Power Query M Ingestion Instructions

1. Open Microsoft Excel (Desktop) -> **Data -> Get Data -> From Other Sources -> Blank Query** -> **Advanced Editor**.
2. Paste each M script in `excel/power_query/` in order:
   - `01_ingest_payments_ledger.pq` (name query: `01_ingest_payments_ledger`)
   - `02_ingest_gateway_settlements.pq` (name query: `02_ingest_gateway_settlements`)
   - `03_ingest_bank_statements.pq` (name query: `03_ingest_bank_statements`)
   - `04_three_way_merge.pq` (name query: `04_three_way_merge`)
3. Update `pDataFolder` in scripts `01`–`03` if your repository path differs from `C:\Users\srijan\Desktop\ledger\sample_data\demo`.
4. Choose **Close & Load To… -> Only Create Connection** for `01`–`03`, and load `04_three_way_merge` to a Table on a new worksheet.

## 4. PivotTable Layout (Exception Reasons & Exposure by Gateway)

1. Click inside `tbl_exceptions` on the `Exceptions_Register` sheet.
2. **Insert -> PivotTable -> New Worksheet** (name it `Pivot_Exceptions_Analysis`).
3. Configure PivotTable fields:
   - **Rows**: `gateway`, then `exception_code`
   - **Columns**: `level` (`PAYMENT`, `SETTLEMENT`)
   - **Values**:
     1. `Count of exception_id` (Header: `Exception Count`)
     2. `Sum of exposure_inr` (Number Format: `₹#,##0.00`, Header: `Total Exposure (INR)`)
     3. `Sum of signed_variance_inr` (Number Format: `₹#,##0.00`, Header: `Signed Variance (INR)`)
   - **Filters / Slicer**: `review_status` (`OPEN`, `IN_REVIEW`, `RESOLVED`)
4. Sort `gateway` descending by `Sum of exposure_inr` to highlight top revenue-leakage drivers.
