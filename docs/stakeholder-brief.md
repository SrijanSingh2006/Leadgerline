# Simulated Client Stakeholder Brief

> **Simulation Notice:** This stakeholder brief represents a **simulated retail finance engagement** created as an independent portfolio project for Data Analyst / Implementation Analyst role readiness. All company names, merchant IDs, gateway references, and bank entries are synthetic.

**To:** Implementation & Analytics Engineering (Ledgerline Project)  
**From:** Meera Nair, Lead — Finance Operations (Simulated Retail Client: *BazaarCart India*)  
**Subject:** Urgent Three-Way Payment Reconciliation & Bank Shortfall Visibility (UPI & Cards)

---

## 1. Business Problem Statement

BazaarCart processes thousands of daily retail checkout transactions in INR across multiple payment gateways (**Razorpay**, **Cashfree**, **PayU**) via **UPI** and **Cards**. Today, Finance reconciles collections manually using disconnected CSV exports and ad-hoc spreadsheets.

Our leadership keeps asking one fundamental question every month-end close:

> **“We collected payments through UPI and cards. Did we receive the correct amount in the bank, and can Finance explain every difference?”**

## 2. Specific Operational Pain Points

1. **Unexplained Bank Shortfalls:** On several settlement batches, gateway settlement summaries imply a net credit that is slightly higher than what lands in our nodal bank account (e.g., an ₹880.00 expected payout posting as ₹875.00). Analysts cannot trace which underlying payments and fee assumptions caused the ₹5.00 gap.
2. **Contracted Fee Leakage vs. Settlement Variance Double-Counting:** When a gateway overcharges MDR (e.g., 250 bps instead of 200 bps), analysts sometimes count the fee overcharge *and* flag the lower bank payout separately. We need Level A (contracted fee leakage) cleanly isolated from Level B (gateway-reported net vs. bank deposit).
3. **Pending vs. Missing Confusion:** Transactions processed late in the day or before a weekend/bank holiday should remain **Pending** during the contracted T+2 business-day window rather than flooding the exception queue prematurely.
4. **Bank Reference Mapping Gaps:** Certain NEFT/RTGS bank statement lines omit `settlement_batch_id` and embed the batch token inside `bank_reference`.
5. **Audit & Rule Simulation:** When a gateway revises MDR pricing, Finance wants to simulate the historical impact ("Rule Replay") before approving the new rule version, and every manual exception resolution must retain an immutable audit trail without altering calculated variances.

## 3. Success Criteria

- Automated daily & on-demand ingestion of all 3 CSV feeds with row-level quarantine for malformed records.
- Exact paise arithmetic (`₹0.01` precision) in PostgreSQL with window-function duplicate detection.
- Interactive exception queue, linked payment-to-batch drill-downs, and an Excel Control Workbook that ties out to zero difference.
