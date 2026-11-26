# Ledgerline Data Dictionary & CSV Feed Specifications

**Scope & Monetary Convention:** All demo and portfolio datasets are **synthetic** and denominated in **INR (`₹`)**. Money values in CSV feeds accept plain decimal strings up to 2 decimal places (`1000.00`, `-250.00`) and are parsed with Python `Decimal` into exact integer **paise** (`BIGINT` in PostgreSQL, e.g., `₹1,000.00` = `100000` paise) using `ROUND_HALF_UP`. Business dates and cutoffs use **`Asia/Kolkata` (IST)**.

---

## Feed 1: Internal Payments Ledger (`payments_ledger`)

Source of truth for orders/payments captured by the retailer's OMS / checkout service.

| Column | Type | Required | Validation & Rules | Matching Role |
| --- | --- | --- | --- | --- |
| `source_entry_id` | String | Yes | Unique per workspace. Repeated identical row skipped; changed payload raises `CONFLICT`. | Source provenance key |
| `merchant_id` | String | Yes | Uppercased & trimmed (`M_RETAIL_01`). | Composite Match Key |
| `gateway` | String | Yes | Uppercased (`RAZORPAY`, `CASHFREE`, `PAYU`). | Composite Match Key |
| `payment_reference` | String | Yes | Raw reference preserved for audit; stripped alphanumeric uppercase (`norm_payment_ref`) used for matching. | Composite Match Key |
| `payment_date` | Date / ISO | Yes | `YYYY-MM-DD` or ISO timestamp converted to `Asia/Kolkata` business date. | Cutoff & window filter |
| `payment_channel` | Enum | Yes | `UPI`, `CARD`, `NETBANKING`, `WALLET`. | Rule precedence key |
| `gross_amount` | Decimal | Yes | Strictly `> 0`, max 2 decimals, no commas or scientific notation. | Gross comparison & fee base |
| `refund_amount` | Decimal | Yes | `>= 0`, max 2 decimals. | Refund comparison |
| `currency` | Char(3) | Yes | Must be `INR`. | Currency guard |

---

## Feed 2: Payment Gateway Settlement Detail (`gateway_settlements`)

Line-item settlement feed exported from acquiring payment gateways.

| Column | Type | Required | Validation & Rules | Matching Role |
| --- | --- | --- | --- | --- |
| `source_entry_id` | String | Yes | Unique per workspace. | Source provenance key |
| `merchant_id` | String | Yes | Uppercased & trimmed. | Composite Match Key (Level A & B) |
| `gateway` | String | Yes | Uppercased. | Composite Match Key (Level A & B) |
| `payment_reference` | String | Yes | Normalized to `norm_payment_ref`. | Level A Match Key |
| `payment_date` | Date / ISO | Yes | Normalized to `Asia/Kolkata`. | Cutoff & batch date |
| `settlement_batch_id` | String | Yes | Normalized to `norm_batch_ref` (`BATCH-RZP-20261110-01`). | Level B Batch Key |
| `gross_amount` | Decimal | Yes | Strictly `> 0`, max 2 decimals. | Level A & B Gross |
| `fee_amount` | Decimal | Yes | `>= 0`, max 2 decimals. Total gateway fee deducted. | Compared to rule `fn_expected_fee_paise` |
| `refund_amount` | Decimal | Yes | `>= 0`, max 2 decimals. | Level A refund diff & Level B deduction |
| `adjustment_amount` | Signed Decimal | Yes | Signed: **negative** = chargeback/clawback/holdback deduction; **positive** = reversal/credit adjustment. | Included in Expected Bank Credit |
| `currency` | Char(3) | Yes | Must be `INR`. | Currency guard |

---

## Feed 3: Bank Statement (`bank_statements`)

Nodal/current account credit entries posted by the settlement bank.

| Column | Type | Required | Validation & Rules | Matching Role |
| --- | --- | --- | --- | --- |
| `bank_entry_id` | String | Yes | Unique per workspace (`BNK-HERO-001`). | Source provenance key |
| `merchant_id` | String | Yes | Uppercased & trimmed. | Level B Match Key |
| `gateway` | String | Yes | Uppercased. | Level B Match Key |
| `settlement_batch_id` | String | Conditional | Optional if `bank_reference` is mappable; otherwise required. | Level B Batch Key |
| `bank_reference` | String | Conditional | UTR or clearing narration (`NEFT-BATCH-RZP-20261110-02`). Prefix stripped when `settlement_batch_id` is blank. | Mapped Batch Key fallback |
| `posting_date` | Date / ISO | Yes | `Asia/Kolkata` credit posting date. | Compared vs `settlement_due_date` |
| `deposit_amount` | Signed Decimal | Yes | Non-zero, max 2 decimals. | Compared vs `expected_bank_credit` |
| `currency` | Char(3) | Yes | Must be `INR`. | Currency guard |
