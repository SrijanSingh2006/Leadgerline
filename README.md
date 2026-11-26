# Ledgerline — Three-Way Payment Reconciliation & Revenue Leakage

> **Synthetic Data Disclaimer:** All merchants, payment references, settlement batches, bank statements, and stakeholder scenarios in this repository are **100% synthetic** and denominated in **INR (`₹`)** with **`Asia/Kolkata` (IST)** business cutoffs.

Ledgerline is a full-stack financial operations and data analytics platform built to answer a retail Finance team's core reconciliation question:

> **“We collected payments through UPI and cards. Did we receive the correct amount in the bank, and can Finance explain every difference?”**

---

## Links & Deployment Status

- **Live Deployed Application (Render + Neon PostgreSQL):** `https://ledgerline-jygl.onrender.com` *(Free-tier Render web instances sleep after 15 minutes of inactivity; the first request may take ~30–50 seconds to cold-start.)*
  - **Pre-Seeded Synthetic Demo Account:** `demo.analyst@example.com` / `LedgerlineDemo#2026` *(or register your own isolated workspace at `https://ledgerline-jygl.onrender.com/register`)*
- **GitHub Repository:** `https://github.com/SrijanSingh2006/Leadgerline`
- **Local Development URL (when running locally):** `http://127.0.0.1:8000` (Mailpit inbox: `http://127.0.0.1:8025`)

---

## System Architecture

Ledgerline packages the built React SPA and FastAPI REST API behind a single origin (`uvicorn`), delegates all heavy matching and accounting invariants to **PostgreSQL 16 PL/pgSQL**, and uses least-privilege database role separation (`ledgerline_migrator` vs `ledgerline_app`).

```mermaid
flowchart LR
    U["Browser (React 19 + TypeScript + Recharts)"] -->|Same-Origin HTTPS/HTTP + HttpOnly Cookie + X-CSRF-Token| API["FastAPI Backend (Python 3.13 + Pydantic v2)"]
    CLI["CLI / Scheduler (reconcile_job.py / scheduler.py)"] -->|Reuses Service Layer| API
    API -->|psycopg 3 Pool (ledgerline_app role)| DB[("PostgreSQL 16")]
    MIG["Migration Runner (migrate.py)"] -->|DDL Only (ledgerline_migrator role)| DB
    API -->|Password Reset SMTP| MP["Mailpit / TLS SMTP"]

    subgraph DB["PostgreSQL 16 Engine"]
        direction TB
        SRC["Source Feeds (payments_ledger, gateway_settlements, bank_statements) + Quarantine"]
        PROC["PL/pgSQL CALL run_reconciliation() (Level A + Level B)"]
        FN["SQL Functions (fn_expected_fee_paise, fn_add_business_days, fn_match_rule_entry)"]
        TRG["Trigger trg_exception_status_audit -> exception_audit_events"]
    end
```

### Core Architectural Decisions
1. **Exact Monetary Arithmetic:** Every rupee figure is parsed with Python `Decimal` (rejecting `> 2` decimal places, commas, or scientific notation) and stored in PostgreSQL as exact integer **paise (`BIGINT`)**.
2. **Zero Double-Counting Two-Level Engine (`CALL run_reconciliation`):**
   - **Level A (Ledger ↔ Gateway + Rules):** Joins normalized `(merchant_id, gateway, norm_payment_ref)` using `CTEs`, `FULL OUTER JOIN`, `COUNT(*) OVER`, `ROW_NUMBER() OVER`, and `SUM() OVER`. Evaluates contracted MDR (`fee_bps` + `fixed_fee_paise`) via `fn_expected_fee_paise` and flags fee overcharges (`FEE_VARIANCE`), gross/refund mismatches, missing records, and ambiguous duplicate references (`AMBIGUOUS_DUPLICATE`).
   - **Level B (Gateway Batch ↔ Bank Statement):** Aggregates gateway lines per batch (`expected_bank_credit = gw_gross - gw_fee - gw_refund + signed_adj` using *reported* gateway fees so Level A fee variance is never double-counted in bank shortfalls), computes SLA due dates with `fn_add_business_days` (skipping weekends and `business_holidays`), and classifies `MATCHED`, `MATCHED_LATE`, `SHORT_SETTLEMENT`, `OVER_SETTLEMENT`, `PENDING`, `MISSING_IN_BANK`, `DUPLICATE_DEPOSIT`, `BANK_ONLY_CREDIT`, and `AMBIGUOUS_BATCH`.
3. **Non-Mutating Rule Replay:** `POST /api/rules/replay` runs draft fee/tolerance/window rules through the exact production `run_reconciliation` stored procedure against a fixed baseline snapshot inside a **rolled-back PostgreSQL transaction**, guaranteeing zero mutation of active rules or official runs.
4. **Concurrency & Audit Integrity:** Per-workspace partial unique index `uq_recon_running_per_workspace` + `pg_advisory_xact_lock` serialize reconciliation runs; PostgreSQL trigger `trg_exception_status_audit` records actor, old/new status, timestamp, and mandatory resolve/reopen reasons while leaving calculated variances immutable.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, TypeScript, Vite 6, Recharts, Lucide React, Responsive CSS (`tabular-nums`, `prefers-reduced-motion`) |
| **Backend** | Python 3.13, FastAPI, Pydantic v2, `pydantic-settings`, `psycopg` 3 + `psycopg_pool`, `uvicorn` |
| **Database** | PostgreSQL 16, SQL, PL/pgSQL stored procedures, window functions, triggers, covering `INCLUDE` indexes |
| **Security & Auth** | Argon2id (`argon2-cffi`), revocable server-side sessions (`HttpOnly`, `SameSite=Lax`, configurable `COOKIE_SECURE`), HMAC-SHA256 CSRF, Origin checks, PostgreSQL rate limiter (`429`), Mailpit SMTP reset, CSV/XLSX formula-injection sanitization |
| **Excel & Analytics** | `openpyxl`, Excel Tables, `SUMIFS`, `XLOOKUP` (`_xlfn.XLOOKUP`), `COUNTIFS`, conditional formatting, Power Query M, PivotTable design |
| **Testing & Delivery** | `pytest`, `httpx`, Playwright (Chromium), Docker multi-stage build, Render Blueprint (`render.yaml`), GitHub Actions CI |

---

## Screenshots

### Overview Dashboard & Finance Reconciliation Bridge
![Overview Dashboard](docs/screenshots/03-dashboard-overview.png)

### Level A Payment Matching & Level B ₹5 Shortfall Traceability
![Level A Payment Reconciliation](docs/screenshots/05-payments-reconciliation-level-a.png)

![Level B Hero 5 INR Shortfall Traceability](docs/screenshots/06-settlements-hero-5rs-shortfall.png)

### Data Imports, Quarantine & Exception Audit Timeline
![Data Imports Preview and History](docs/screenshots/04-imports-preview-and-history.png)

![Exception Queue and Audit Timeline](docs/screenshots/07-exceptions-and-audit-timeline.png)

### Rule Replay Simulator, Run History & Excel/CSV Reports
![Rules and Rule Replay Simulator](docs/screenshots/08-rules-and-rule-replay.png)

![Runs History and Late Statement Arrival](docs/screenshots/09-runs-history-and-late-arrival.png)

![Reports and Excel Downloads](docs/screenshots/10-reports-and-excel.png)

### Auth, Account Security, Mailpit Reset & Mobile View

| Login | Register |
| :---: | :---: |
| ![Login](docs/screenshots/01-login.png) | ![Register](docs/screenshots/02-register.png) |

| Account & Session Security | Mailpit Reset Email | Mobile Layout (`390×844`) |
| :---: | :---: | :---: |
| ![Account Settings](docs/screenshots/11-account-settings.png) | ![Mailpit Inbox](docs/screenshots/13-mailpit-reset-email.png) | ![Mobile Dashboard](docs/screenshots/12-mobile-dashboard.png) |

---

## Docker Setup & Best Alternatives When Running From GitHub (Without Local Docker)

This repository ships with full Docker support ([Dockerfile](Dockerfile) + [docker-compose.yml](docker-compose.yml)), **and** cloud/local alternatives so you never need Docker installed on your own laptop:

### 1. Best Alternative When Not Running on Your Local Machine (GitHub → Render + Neon Cloud)
This is what powers the live link `https://ledgerline-jygl.onrender.com`:
- **How the app builds & runs without local Docker:** Render connects directly to `https://github.com/SrijanSingh2006/Leadgerline`, executes the multi-stage [Dockerfile](Dockerfile) in **Render's cloud builders** (compiling the React + Vite frontend and packaging FastAPI + Python 3.13), and runs [scripts/render_start.sh](scripts/render_start.sh) to apply pending SQL migrations and start Uvicorn behind HTTPS.
- **Database (`postgres` container replacement):** Replaced by managed **Neon PostgreSQL 18** (`DATABASE_URL` and `MIGRATION_DATABASE_URL` environment variables on Render).
- **Scheduled Jobs (`scheduler` container replacement):** On cloud deployments where your local machine is off, scheduled reconciliation runs (`python backend/app/jobs/reconcile_job.py`) can be triggered via a **Render Cron Job** or a **GitHub Actions `schedule` (`cron`)** workflow passing `DATABASE_URL` as a GitHub Secret.
- **Password Reset Email (`mailpit` container replacement):** Mailpit is a local dev SMTP sink (`127.0.0.1:1025`). In cloud production, set `SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USE_TLS=true`, `SMTP_USERNAME`, and `SMTP_PASSWORD` (e.g., Brevo, Resend, or Gmail App Password).

> **Deploying your own fork on Render (`render.yaml`):** Use `https://render.com/deploy?repo=https://github.com/SrijanSingh2006/Leadgerline`. If your Render workspace already uses its single free Render Postgres slot, keep using a free [Neon](https://neon.tech) PostgreSQL 16+ database and pass its connection string as `DATABASE_URL` and `MIGRATION_DATABASE_URL`.

### 2. Local Machine Alternative Without Docker (Windows / Linux)
If running locally without Docker Desktop, use the native launchers:
```powershell
# Windows (auto-manages portable PostgreSQL 16 + Mailpit + migrations + React build + FastAPI)
powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1
# Optional: include background scheduler daemon
powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1 -WithScheduler
```
Linux/macOS equivalent (requires local PostgreSQL 16+):
```bash
chmod +x scripts/start_local.sh && ./scripts/start_local.sh
```
Open `http://127.0.0.1:8000` (Mailpit inbox at `http://127.0.0.1:8025`).

### 3. Docker Compose (For Any Machine or VM With Docker Installed)
```bash
cp .env.example .env
docker compose up --build -d
```
Starts all 5 services (`postgres`, `mailpit`, `migrate`, `app`, `scheduler`) at `http://localhost:8000` (Mailpit at `http://localhost:8025`).

---

## Verification, Benchmarks & Excel Artifacts

| Check | Command | Verified Result |
| --- | --- | --- |
| **Backend, DB & Security Tests** | `cd backend && python -m pytest -p no:cacheprovider -vv` | **13 passed** (`7.52s`) — runtime role DDL block, Argon2id, CSRF/Origin, `429` rate limits, Mailpit reset/expiry/reuse, tenant isolation, CSV quarantine/conflicts, ₹5 shortfall & late statement arrival, `409` concurrency guard, non-mutating Rule Replay, DB audit trigger, formula escaping, 100% accuracy / 0 false matches on labeled cases |
| **Playwright Browser E2E** | `cd backend && python -m pytest -p no:cacheprovider ..\e2e\test_browser_e2e.py -vv` | **1 passed** (`5.28s`), **0** console/page/HTTP 5xx errors across all 13 UI & Mailpit steps |
| **Frontend Build** | `cd frontend && npm run typecheck && npm run build` | **0 TypeScript errors**, production bundle built |
| **100k SQL Benchmark** | `python scripts/benchmark_sql.py --rows 100000 --runs 5` | **Before:** `1,492.33 ms` median (`Seq Scan` + `13.16 MB` disk sorts) → **After:** `549.90 ms` median (**2.71× faster / -63.2%**, dual `Index Only Scan`, `Heap Fetches: 0`, `temp read=0 written=0`) |
| **Dependency Audits** | `cd frontend && npm audit`; OSV PyPI query on `backend/requirements.txt` | **Frontend:** `0` vulns (`113` packages). **Backend:** Upgraded `python-dotenv` `1.2.1 → 1.2.4` (`GHSA-mf9w-mj56-hr94`), re-audited **`0` vulns** (`11` packages) |

---

## Repository Structure

```text
.
├── .github/workflows/ci.yml   # Automated CI: migrations, pytest, Playwright E2E, dependency audits
├── backend/                   # FastAPI app, services, routers, CLI scheduler & pytest suite
├── migrations/                # Versioned SQL & PL/pgSQL migrations (0001..0005)
├── frontend/                  # React + TypeScript + Vite + Recharts SPA
├── e2e/                       # Playwright desktop & mobile E2E test
├── excel/                     # 7-sheet Control Workbook (.xlsx), Power Query M scripts & PivotTable guide
├── sample_data/               # CSV feed templates & deterministic synthetic demo feeds
├── scripts/                   # Local runners, Render startup script, 100k SQL benchmark & data generator
├── docs/                      # ER diagram, data dictionary, stakeholder brief, mapping, audit & screenshots
├── Dockerfile                 # Multi-stage single-origin build
├── docker-compose.yml         # Full container stack (Postgres, Mailpit, Migrate, App, Scheduler)
├── render.yaml                # Render Blueprint deployment spec
└── .env.example               # Environment configuration template
```

### Documentation Index
- [Entity-Relationship Diagram](docs/er-diagram.md) • [Data Dictionary](docs/data-dictionary.md) • [Source-to-Target Mapping](docs/source-to-target-mapping.md)
- [Business Rules & KPIs](docs/business-rules-and-kpis.md) • [Simulated Stakeholder Brief](docs/stakeholder-brief.md) • [UAT & Runbook](docs/uat-and-handoff.md)
- [3-Minute Demo Script](docs/demo-script-3min.md) • [100k SQL Benchmark](docs/performance-benchmark.md) • [Security & Audit Report](docs/security-and-audit-report.md)
- [Acceptance Matrix](docs/acceptance-matrix.md) • [Excel & Power Query Setup](excel/README_Excel_Setup.md) • [Resume Bullets](docs/resume-bullets.md)
