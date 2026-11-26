# Source-to-Target Mapping & Transformation Rules

## 1. Normalization & Canonical Keys

| Target Concept | Source Feed(s) | Transformation Rule | SQL / Python Implementation |
| --- | --- | --- | --- |
| `norm_payment_ref` | Ledger, Gateway | Trim, uppercase, strip all non-alphanumeric chars (`RZP-PAY-1001` → `RZPPAY1001`). Raw `payment_reference` retained for audit. | `fn_normalize_ref()` / `normalize_ref()` |
| `norm_batch_ref` | Gateway, Bank | If `settlement_batch_id` non-blank, normalize via `fn_normalize_ref`. Else strip leading `NEFT-`, `IMPS-`, `RTGS-`, `UTR-` (with `-`, `:`, or space) from `bank_reference` and normalize. | `fn_normalize_batch_ref()` / `normalize_batch_ref()` |
| Monetary Paise (`BIGINT`) | All 3 feeds | Parse plain decimal string via `Decimal`, reject `> 2` decimal places, commas, NaN/Inf, scientific notation; multiply by `100` (`ROUND_HALF_UP`). | `parse_money_paise()` |
| Business Date (`DATE`) | All 3 feeds | Accept `YYYY-MM-DD` or ISO-8601 timestamp; convert timestamp to `Asia/Kolkata` before extracting date. | `parse_ist_date()` |
| `row_fingerprint` | All 3 feeds | Canonical SHA-256 of normalized fields; distinguishes idempotent re-uploads from conflicting source ID modifications. | `_compute_row_fingerprint()` |

## 2. Import Error Policy (File-Level Block vs. Row Quarantine)

| Condition | Handling | Impact on Run |
| --- | --- | --- |
| Empty file, non-UTF-8, missing required CSV headers, `>10 MB`, `>100,000` rows | **File Rejected (HTTP 400/413/422)** | No preview batch committed. |
| Exact `file_hash` already `COMMITTED` for same feed & workspace | **Idempotent Skip** | `0` duplicate rows created; preview warns analyst. |
| Invalid date, bad decimal money (`100.123`), unsupported currency (`USD`), negative gross/fee | **Row Quarantined** (`import_quarantine_rows`) | Valid rows in same file still commit atomically upon confirm. |
| Repeated `source_entry_id` with identical fingerprint | **Idempotent Row Skip** | Committed row untouched. |
| Repeated `source_entry_id` with different fingerprint | **Conflict Quarantined** (`CONFLICT`) | Original committed row preserved; anomaly logged. |
| Distinct `source_entry_id` sharing same `norm_payment_ref` | **Accepted & Preserved** | Both rows stored so Level A SQL detects `AMBIGUOUS_DUPLICATE`. |

## 3. Sign Conventions & Rounding

- **Expected Fee:** `ROUND((gross_paise * fee_bps) / 10000.0, 0) + fixed_fee_paise` (PostgreSQL `ROUND` on positive `NUMERIC` = half-away-from-zero, matching Python `ROUND_HALF_UP`).
- **Gateway Adjustments:** Negative (`-250.00`) = chargeback/clawback/penalty deducted from settlement payout; Positive (`+100.00`) = reversal/credit returned to merchant.
- **Expected Bank Credit:** `gw_gross_paise - gw_fee_paise - gw_refund_paise + gw_adjustment_paise`.
- **Variances:**
  - Level A `fee_variance_paise = actual_fee_paise - expected_fee_paise` (positive = gateway overcharged MDR).
  - Level B `bank_variance_paise = actual_bank_deposit_paise - expected_bank_credit_paise` (negative = bank shortfall, e.g., `-500` paise = `-₹5.00`).
