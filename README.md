# Ledgerline — Three-Way Payment Reconciliation & Revenue Leakage

> **Synthetic Data & Scope Disclaimer:** All merchants, orders, payment references, gateway settlement batches, bank statements, and stakeholder scenarios in this repository are **100% synthetic** and denominated in **INR (`₹`)** with **`Asia/Kolkata` (IST)** business cutoffs for portfolio demonstration.

Ledgerline is an end-to-end financial operations and data analytics platform built to answer a retail Finance team's core close question:

> **“We collected payments through UPI and cards. Did we receive the correct amount in the bank, and can Finance explain every difference?”**

Designed as an interview-ready portfolio project for **Data Analyst / Implementation & Analytics** roles, highlighting **PostgreSQL 16 SQL & PL/pgSQL** (CTEs, `FULL OUTER JOIN`, window functions, stored procedures, triggers), **Advanced Microsoft Excel & Power Query**, **Python / FastAPI automation**, **React / TypeScript / Recharts**, and **security-hardened delivery**.

---

## Table of Contents

1. [Live Local URL & Demo Credentials](#live-local-url--demo-credentials)
2. [Application Walkthrough & Screenshots](#application-walkthrough--screenshots)
3. [Architecture & Tech Stack](#architecture--tech-stack)
4. [SQL Reconciliation Engine & Database Design](#sql-reconciliation-engine--database-design)
5. [Three-Feed CSV Ingestion & Quarantine Rules](#three-feed-csv-ingestion--quarantine-rules)
6. [Quick Start (Docker Compose — Single Origin)](#quick-start-docker-compose--single-origin)
7. [Running Locally Without Docker (Windows / Linux)](#running-locally-without-docker-windows--linux)
8. [Hosted / Cloud Deployment Guide](#hosted--cloud-deployment-guide)
9. [Advanced Excel Control Workbook & Power Query](#advanced-excel-control-workbook--power-query)
10. [Testing, Security Audits & 100k SQL Benchmark](#testing-security-audits--100k-sql-benchmark)
11. [Project Structure & Documentation Index](#project-structure--documentation-index)

---

## Live Local URL & Demo Credentials

When running locally via the packaged server (`uvicorn` or Docker Compose), both the built React frontend and FastAPI API are served from a single origin:

- **Application URL:** `http://127.0.0.1:8000` (or `http://localhost:8000`)
- **Mailpit Email Inspector (Local Password Reset Testing):** `http://127.0.0.1:8025`
- **Pre-Seeded Local Synthetic Demo Account (when populated locally):**
  - **Email:** `demo.analyst@example.com`
  - **Password:** `LedgerlineDemo#2026`
  - Or register a brand-new isolated workspace directly at `http://127.0.0.1:8000/register`.

---

## Application Walkthrough & Screenshots

### 1. Overview Dashboard & Finance Reconciliation Bridge
Answers the retailer question immediately with explicit match-rate denominators, a **zero-double-counting Finance Bridge** separating Level A contracted fee variance (`₹12.50`) from Level B bank settlement discrepancies (`-₹441.00`), Recharts gateway & daily gross/fee trend charts, and clickable exception breakdowns.

![Overview Dashboard](docs/screenshots/03-dashboard-overview.png)

### 2. Level A (Payment Matching) & Level B (Batch Settlement Traceability)
- **Level A** joins normalized keys (`merchant_id`, `gateway`, `norm_payment_ref`) across Ledger and Gateway feeds while detecting fee leakage (`CF-PAY-2001`), refund differences (`RZP-PAY-2002`), amount differences (`PAYU-PAY-2003`), missing rows, and ambiguous duplicates (`PAYU-DUP-4001`).
- **Level B** aggregates gateway lines by settlement batch (`expected_bank_credit = gw_gross - gw_fee - gw_refund + signed_adj`) and traces the **₹5.00 shortfall** (`BATCH-RZP-20261110-01`: `₹1,000.00` gross − `₹20.00` fee − `₹100.00` refund = `₹880.00` expected vs `₹875.00` bank deposit) down to its constituent payments and rule `v1`.

![Level A Payment Reconciliation](docs/screenshots/05-payments-reconciliation-level-a.png)

![Level B Hero 5 INR Shortfall Traceability](docs/screenshots/06-settlements-hero-5rs-shortfall.png)

### 3. Data Imports, Row-Level Validation Preview & Provenance
Supports downloading CSV templates, loading the synthetic demo dataset, previewing accepted vs. quarantined/conflicting rows before commit, and inspecting SHA-256 file hashes and quarantine evidence.

![Data Imports Preview and History](docs/screenshots/04-imports-preview-and-history.png)

### 4. Exception Queue & PostgreSQL Trigger Audit Timeline
Supports `OPEN` → `IN_REVIEW` → `RESOLVED` → `OPEN` (Reopen) workflows with mandatory reasons enforced in both Pydantic and PostgreSQL. Every state change writes an immutable audit row via trigger `trg_exception_status_audit` while preserving the original calculated variance.

![Exception Queue and Audit Timeline](docs/screenshots/07-exceptions-and-audit-timeline.png)

### 5. Business Rules & Non-Mutating Rule Replay Simulator
Edits contracted fee bps, fixed fees, tolerances, and business-day windows with explicit specificity precedence (`Merchant+Gateway+Channel > Gateway+Channel > Gateway > Workspace Default`). Running **Rule Replay Preview** executes `run_reconciliation` inside a **rolled-back PostgreSQL transaction**, proving `CF-PAY-2001` flips `FEE_VARIANCE → MATCHED` (`-₹12.50` exposure) without altering active Rule `v1` or official runs.

![Rules and Rule Replay Simulator](docs/screenshots/08-rules-and-rule-replay.png)

### 6. Reconciliation Runs, Late Bank Statements & Scheduled Automation
Executes manual or CLI/cron scheduled runs with `Asia/Kolkata` business cutoffs. Demonstrates **Run #1** (`As-Of 2026-11-12`, keeping `BATCH-RZP-20261111-LATE` cleanly in `PENDING`) vs. **Run #2** (`As-Of 2026-11-16`, transitioning it to `MATCHED_LATE` after uploading `bank_statements_late_arrival.csv` while preserving Run #1's snapshot).

![Runs History and Late Statement Arrival](docs/screenshots/09-runs-history-and-late-arrival.png)

### 7. Reports & Excel Control Workbook Exports
Provides authorized CSV and `.xlsx` exports (Finance Summary, Payment Results, Settlement Results, Exception Review, and full 7-sheet Reconciliation Control Workbook) matching Dashboard totals identically with formula-injection sanitization on untrusted strings.

![Reports and Excel Downloads](docs/screenshots/10-reports-and-excel.png)

### 8. Authentication, Mailpit Password Reset, Account Security & Mobile Layout

| Login | Registration |
| :---: | :---: |
| ![Login](docs/screenshots/01-login.png) | ![Register](docs/screenshots/02-register.png) |

| Account & Session Security | Mailpit Password Reset Email |
| :---: | :---: |
| ![Account Settings](docs/screenshots/11-account-settings.png) | ![Mailpit Inbox](docs/screenshots/13-mailpit-reset-email.png) |

| Responsive Mobile Layout (`390×844`) |
| :---: |
| ![Mobile Dashboard](docs/screenshots/12-mobile-dashboard.png) |

---

## Architecture & Tech Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| **Frontend** | React 19, TypeScript, Vite, Recharts, Lucide Icons, Responsive CSS | Single-page financial ops console (`tabular-nums`, accessible badges, `prefers-reduced-motion` support) |
| **Backend** | Python 3.13, FastAPI, Pydantic v2, `psycopg` 3 + `psycopg_pool`, `openpyxl` | REST API, CSV ingestion, report generation, CLI jobs, serves built React SPA on same origin |
| **Database** | PostgreSQL 16+, SQL & PL/pgSQL, Versioned SQL Migrations | Exact integer paise (`BIGINT`), `run_reconciliation` stored procedure, triggers, separate `ledgerline_migrator` & `ledgerline_app` roles |
| **Security** | Argon2id (`argon2-cffi`), HMAC-SHA256 CSRF, Server Sessions, Mailpit SMTP | Revocable session cookies, PostgreSQL rate limiting (`429`), workspace tenant isolation, formula-injection escaping |
| **Testing** | `pytest`, `httpx`, Playwright (Chromium), OSV/npm audits | 13 integration/security/accuracy tests + live Playwright E2E + 100k PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` benchmark |

---

## SQL Reconciliation Engine & Database Design

See [Entity-Relationship Diagram](docs/er-diagram.md) and [migrations/0004_functions_procedures_triggers.sql](migrations/0004_functions_procedures_triggers.sql).

### Window Functions & SQL Constructs Used in Production Workflow

1. **`COUNT(*) OVER (PARTITION BY merchant_id, gateway, norm_payment_ref)`** — Detects duplicate business payment references on both Ledger and Gateway feeds while retaining distinct `source_entry_id` rows, routing collisions into `AMBIGUOUS_DUPLICATE` without falsely pairing by amount.
2. **`ROW_NUMBER() OVER (PARTITION BY merchant_id, gateway, norm_payment_ref ORDER BY payment_date, id)`** — Deterministically orders candidate entries inside ambiguous key groups for audit trace serialization.
3. **`SUM(gross_paise) OVER (...)`** — Computes rolling daily gateway gross (`vw_daily_gateway_reconciliation`) and batch-level gross context inside Level A & analytics views.
4. **`FULL OUTER JOIN`** — Preserves records present only on Ledger (`MISSING_IN_GATEWAY`), only on Gateway (`MISSING_IN_LEDGER`), only on Bank (`BANK_ONLY_CREDIT`), or missing bank credit (`PENDING` vs. `MISSING_IN_BANK`).
5. **Reusable SQL Functions:** `fn_normalize_ref()`, `fn_normalize_batch_ref()`, `fn_expected_fee_paise()`, `fn_add_business_days()`, and `fn_match_rule_entry()`.

---

## Three-Feed CSV Ingestion & Quarantine Rules

Full field specs and normalization rules are documented in [Data Dictionary](docs/data-dictionary.md) and [Source-to-Target Mapping](docs/source-to-target-mapping.md).

1. **Internal Payments Ledger (`payments_ledger`):** `source_entry_id,merchant_id,gateway,payment_reference,payment_date,payment_channel,gross_amount,refund_amount,currency`
2. **Gateway Settlement Detail (`gateway_settlements`):** `source_entry_id,merchant_id,gateway,payment_reference,payment_date,settlement_batch_id,gross_amount,fee_amount,refund_amount,adjustment_amount,currency`
3. **Bank Statement (`bank_statements`):** `bank_entry_id,merchant_id,gateway,settlement_batch_id,bank_reference,posting_date,deposit_amount,currency`

- **Idempotency & Conflict Safety:** Re-uploading an identical file hash skips duplicate insertion. Re-using a `source_entry_id` with modified values is flagged `CONFLICT` and quarantined while preserving committed source provenance. Distinct `source_entry_id` rows sharing a `payment_reference` are preserved so reconciliation surfaces true business duplicates.

---

## Quick Start (Docker Compose — Single Origin)

```bash
cp .env.example .env
docker compose up --build -d
```

- **App URL:** `http://localhost:8000`
- **Mailpit UI:** `http://localhost:8025`
- Services orchestrated by [docker-compose.yml](docker-compose.yml): `postgres` (PostgreSQL 16 + [00-roles.sql](docker/postgres-init/00-roles.sql)), `mailpit`, `migrate`, `app`, and `scheduler`.

---

## Running Locally Without Docker (Alternative Setup — Windows / Linux)

If Docker Desktop is not available on your machine, you can run the **entire stack** (PostgreSQL 16 + Mailpit + migrations + React frontend + FastAPI server + optional scheduler) natively with one script:

### One-Command Windows Launcher (Recommended Alternative to Docker)
```powershell
cd c:\Users\srijan\Desktop\ledger
powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1
# Or include the background scheduler daemon:
powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1 -WithScheduler
```
This script automatically downloads/reuses portable PostgreSQL 16 and Mailpit under `%LOCALAPPDATA%\ledgerline-tools` (keeping the Git repository clean), creates `.env`, initializes roles/databases, applies SQL migrations, builds the React SPA if needed, and starts `http://127.0.0.1:8000` + Mailpit `http://127.0.0.1:8025`.

### One-Command Linux / macOS Launcher
Ensure PostgreSQL 16+ is running locally and configured in `.env`, then run:
```bash
chmod +x scripts/start_local.sh
./scripts/start_local.sh
```

### Manual Step-by-Step Setup (Windows / Linux)
- Python 3.11+ (verified on 3.13.7)
- Node.js 20+ & npm (verified on Node v26.7.0 / npm 11.19.0)
- PostgreSQL 16+ & Mailpit

### Setup Steps
1. **Create environment config:** Copy `.env.example` to `.env` and update DB/SMTP values (`127.0.0.1` recommended on Windows).
2. **Provision PostgreSQL roles & databases:**
   ```sql
   -- Run against postgres database
   CREATE ROLE ledgerline_migrator LOGIN PASSWORD 'ledgerline_migrator_dev_pw';
   CREATE ROLE ledgerline_app LOGIN PASSWORD 'ledgerline_app_dev_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
   CREATE DATABASE ledgerline OWNER ledgerline_migrator;
   CREATE DATABASE ledgerline_test OWNER ledgerline_migrator;
   ```
   Grant schema privileges (`GRANT ALL ON SCHEMA public TO ledgerline_migrator;` on both databases).
3. **Install dependencies & build frontend:**
   ```bash
   cd frontend && npm install && npm run build
   cd ../backend && pip install -r requirements-dev.txt
   ```
4. **Apply versioned SQL migrations:**
   ```bash
   cd backend
   python app/jobs/migrate.py
   ```
5. **Start Mailpit & Ledgerline server:**
   ```bash
   mailpit --smtp 127.0.0.1:1025 --listen 127.0.0.1:8025
   cd backend
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
6. **Optional CLI Scheduled Job:**
   ```bash
   cd backend
   python app/jobs/reconcile_job.py --as-of-date 2026-11-12
   ```

---

## Hosted / Cloud Deployment Guide (No Docker Required)

In accordance with the portfolio requirement *"Do not publish the application externally"*, no public cloud URL has been provisioned automatically. When you push this repository to GitHub and want to host it without Docker:

### Option A: One-Click Blueprint on Render (Free Tier Compatible, Native Python + Node)
This repo includes [render.yaml](render.yaml), which builds the React frontend (`npm ci && npm run build`) and runs FastAPI + SQL migrations natively without needing Docker:
1. Push this repository to GitHub.
2. In Render Dashboard, click **New → Blueprint** and connect your GitHub repository.
3. Render provisions `ledgerline-db` (PostgreSQL 16) and `ledgerline-app` (FastAPI + SPA).
4. Set the prompt-once env vars (`APP_BASE_URL`, `CORS_ALLOWED_ORIGINS`, and your SMTP provider credentials such as Brevo/Resend/Gmail app SMTP on port `587`).
5. Visit your Render URL (`https://<your-service>.onrender.com`).

### Option B: Any Container / PaaS Host Using `Dockerfile`
1. Build and run [Dockerfile](Dockerfile) (`uvicorn app.main:app --host 0.0.0.0 --port 8000`), which serves both `/api/*` and the built `frontend/dist` SPA on a single origin.
2. Attach a managed **PostgreSQL 16+** database with separate `MIGRATION_DATABASE_URL` (`ledgerline_migrator`) and `DATABASE_URL` (`ledgerline_app`) credentials, running `python app/jobs/migrate.py` as a pre-deploy release command.
3. Configure production environment variables behind TLS/HTTPS:
   - `APP_ENV=production`
   - `APP_BASE_URL=https://your-domain.example`
   - `CORS_ALLOWED_ORIGINS=https://your-domain.example`
   - `COOKIE_SECURE=true`
   - `SESSION_SECRET=<64-char random hex>`
   - `SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USE_TLS=true`, `SMTP_USERNAME`, `SMTP_PASSWORD`
4. Run `python app/jobs/scheduler.py` (or platform cron calling `python app/jobs/reconcile_job.py`) as a worker service.

---

## Advanced Excel Control Workbook & Power Query

- **Workbook:** [excel/Ledgerline_Control_Workbook.xlsx](excel/Ledgerline_Control_Workbook.xlsx) (rebuilt reproducibly via `python scripts/build_excel_workbook.py`)
  - 7 sheets: `Executive_Control`, `Payments_Ledger`, `Gateway_Settlements`, `Bank_Statements`, `Payment_Recon`, `Settlement_Recon`, `Exceptions_Register`.
  - Uses Excel Tables, `SUMIFS`, `_xlfn.XLOOKUP` (`XLOOKUP`), `COUNTIFS`, variance formulas, and conditional formatting (`PASS` / `CHECK` independent tie-out on `₹27,000.00` ledger gross, `₹26,150.00` gateway gross, `₹535.50` reported fees, `₹23,105.50` bank deposits).
- **Power Query M & PivotTable Guide:** [excel/power_query/](excel/power_query) and [excel/README_Excel_Setup.md](excel/README_Excel_Setup.md). *(Note: Desktop Excel COM refresh was unavailable in the local build environment due to `TYPE_E_CANTLOADLIBRARY`, so workbook structure and formulas were verified via `openpyxl`, while desktop COM refresh remains unverified.)*

---

## Testing, Security Audits & 100k SQL Benchmark

| Suite / Tool | Command | Result |
| --- | --- | --- |
| **Backend, DB & Security Tests** | `cd backend && python -m pytest -vv` | **13 passed** (`10.56s`) — DDL privilege isolation, Argon2id, CSRF/Origin, `429` rate limits, Mailpit password reset/reuse/expiry, cross-workspace isolation, CSV quarantine/conflicts, all Level A/B + ₹5 shortfall + late statement scenarios, `409` concurrency guard, non-mutating Rule Replay, DB audit trigger, CSV/XLSX formula-injection sanitization, 100% accuracy / 0 false matches on labeled ground truth |
| **Playwright Browser E2E** | `cd backend && python -m pytest ..\e2e\test_browser_e2e.py -vv` | **1 passed** (`5.22s`) — desktop & mobile (`390×844`), keyboard/modal `Esc`, Recharts SVG rendering, real XLSX download |
| **Live Full-App Verification** | `python scripts/verify_and_capture_screenshots.py` | **0 console errors, 0 page errors, 0 HTTP 5xx errors** across all 13 screens & Mailpit flow |
| **Frontend Build** | `cd frontend && npm run typecheck && npm run build` | **0 TypeScript errors**, built cleanly (`5.32s`) |
| **100k PostgreSQL Benchmark** | `python scripts/benchmark_sql.py --rows 100000 --runs 5` | **Before:** `1,492.33 ms` median (`Seq Scan` + `13.16 MB` disk sorts) → **After:** `549.90 ms` median (**2.71× faster / -63.2%**, dual `Index Only Scan`, `Heap Fetches: 0`, `temp read=0 written=0`) |
| **Dependency Security Audits** | `cd frontend && npm audit`; OSV.dev PyPI batch check | **Frontend:** `0` vulnerabilities (`113` packages). **Backend:** Upgraded `python-dotenv` `1.2.1 → 1.2.4` (`GHSA-mf9w-mj56-hr94`), re-audited **`0` vulnerabilities** (`11` packages). |

---

## Project Structure & Documentation Index

```text
ledger/
├── backend/                  # FastAPI app, services, routers, CLI jobs & pytest suite
├── migrations/               # Versioned SQL & PL/pgSQL migrations (0001..0005)
├── frontend/                 # React + TypeScript + Vite + Recharts SPA
├── e2e/                      # Playwright Chromium E2E test suite
├── excel/                    # Formatted Control Workbook, Power Query M scripts & setup guide
├── sample_data/              # CSV templates & deterministic synthetic demo feeds
├── scripts/                  # Data generator, 100k SQL benchmark, Excel builder, screenshot verifier & packager
├── docker/                   # PostgreSQL role initialization SQL
├── docs/                     # Stakeholder, mapping, ER, benchmark, security & screenshot assets
├── Dockerfile                # Multi-stage single-origin container build
├── docker-compose.yml        # Full stack: postgres, mailpit, migrate, app, scheduler
├── .github/workflows/ci.yml  # Automated CI pipeline
└── .env.example              # Environment template (secrets excluded from Git & archive)
```

### Documentation Links
- [Entity-Relationship Diagram](docs/er-diagram.md)
- [Data Dictionary](docs/data-dictionary.md)
- [Simulated Stakeholder Brief](docs/stakeholder-brief.md)
- [Source-to-Target Mapping](docs/source-to-target-mapping.md)
- [Business Rules & KPI Definitions](docs/business-rules-and-kpis.md)
- [UAT, Maintenance & Production Runbook](docs/uat-and-handoff.md)
- [3-Minute Interview Demo Script](docs/demo-script-3min.md)
- [SQL 100k Performance Benchmark](docs/performance-benchmark.md)
- [Security & Dependency Audit Report](docs/security-and-audit-report.md)
- [Acceptance Verification Matrix](docs/acceptance-matrix.md)
- [Excel Power Query & PivotTable Guide](excel/README_Excel_Setup.md)
- [Resume Bullet Templates](docs/resume-bullets.md)
