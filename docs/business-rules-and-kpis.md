# Business Rules, Precedence, and KPI Definitions

## 1. Fee & Settlement Rule Precedence

`fn_match_rule_entry(rule_version_id, merchant_id, gateway, payment_channel)` selects the single highest-specificity entry using bitmask weighting:

| Specificity Tier | `merchant_id` | `gateway` | `payment_channel` | Weight |
| --- | --- | --- | --- | --- |
| Exact Override | Exact | Exact | Exact | `7` |
| Gateway + Channel | `*` | Exact | Exact | `3` |
| Gateway Default | `*` | Exact | `*` | `2` |
| Workspace Default | `*` | `*` | `*` | `0` |

Ties break by `priority ASC, id ASC`. All rule fields are range-checked in both Pydantic and PostgreSQL (`fee_bps` `0..1500`, `fixed_fee_paise` `0..50000`, tolerances `0..10000`, `settlement_window_days` `0..15`).

## 2. Business-Day Calendar (`Asia/Kolkata`)

`fn_add_business_days(payment_date, settlement_window_days, workspace_id)` advances forward skipping:
1. Saturdays & Sundays (`EXTRACT(ISODOW FROM date) IN (6, 7)`)
2. Any holiday configured in `business_holidays` (`workspace_id IS NULL OR workspace_id = p_workspace_id`)

**Example in Demo:** Payment on `2026-11-06` (Friday) with `T+2` skips weekend `Nov 7–8` (also simulated Diwali holiday `Nov 8`) -> Due Date **`2026-11-10`** (Tuesday).

## 3. KPI Definitions & Non-Double-Counting Proof

Every metric displayed on the Overview Dashboard and exported in Finance Summary CSV/XLSX shares the exact same SQL aggregation computed inside `run_reconciliation`:

- **Transaction Match Rate (Level A):** `payment_matched / payment_total`  
  *Denominator:* All distinct `(merchant_id, gateway, norm_payment_ref)` keys present up to `as_of_date` and `cutoff_ts`.
- **Settlement Match Rate (Level B):** `(settlement_matched_on_time + settlement_matched_late) / settlement_eligible_settled`  
  *Denominator:* All batches excluding `PENDING` (batches within their `settlement_due_date >= as_of_date`). Keeping `PENDING` in its own card prevents false alarms on unsettled T+2 batches.
- **Level A Fee Variance (Signed):** Sum of `actual_fee_paise - expected_fee_paise` across `FEE_VARIANCE` payment records.
- **Level B Bank Variance (Signed):** Sum of `actual_bank_deposit_paise - expected_bank_credit_paise` across non-`PENDING` batches, where `expected_bank_credit_paise` subtracts **reported** gateway fees (`gw_fee_paise`), NOT contracted expected fees!
  - *Why this prevents double-counting:* On `CF-PAY-2001` (`₹2,500` gross, contracted fee `₹50.00`, actual gateway fee `₹62.50`), the bank rightly deposits `₹2,437.50`. Level A captures the **`₹12.50` MDR overcharge** (`FEE_VARIANCE`), while Level B marks the bank payout **`MATCHED` (`₹0.00` variance)**.
- **Signed Variance vs. Absolute Exposure:**
  - *Signed Variance* shows net cash direction (shortfalls negative, over-credits positive).
  - *Absolute Exposure* sums `exposure_paise >= 0` across open/all breaks so an over-settlement does not cancel out a shortfall in operational risk totals.
