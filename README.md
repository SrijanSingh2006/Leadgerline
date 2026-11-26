# Ledgerline — Three-Way Payment Reconciliation & Revenue Leakage

> **Synthetic Data & Scope Disclaimer:** All merchants, orders, payment references, settlement batches, bank statements, and stakeholder scenarios in this project are **100% synthetic** and denominated in **INR (`₹`)** using **`Asia/Kolkata` (IST)** business cutoffs.

---

## Live Deployment & Repository

- **Live Application:** https://ledgerline-jygl.onrender.com *(Hosted on Render + Neon PostgreSQL; free-tier instances sleep after ~15 minutes of inactivity, so the first wake-up request may take 30–50 seconds.)*
- **Pre-Seeded Demo Credentials:**
  - **Email:** `demo.analyst@example.com`
  - **Password:** `LedgerlineDemo#2026`
  - *(Or register your own isolated workspace at https://ledgerline-jygl.onrender.com/register)*
- **GitHub Repository:** https://github.com/SrijanSingh2006/Leadgerline

---

## What the Project Is & Problem Solved

Retailers accepting **UPI and Card** payments across multiple gateways (`Razorpay`, `Cashfree`, `PayU`) receive three disconnected data feeds: internal checkout/OMS ledgers, gateway settlement reports, and bank statements. Finance teams face one recurring close question:

> **“We collected payments through UPI and cards. Did we receive the correct amount in the bank, and can Finance explain every difference?”**

### Key Challenges Addressed
1. **Unexplained Bank Shortfalls:** Tracing a batch shortfall (e.g., `₹1,000` gross − `₹20` fee − `₹100` refund = `₹880` expected vs `₹875` bank credit → **`-₹5.00` shortfall**) back to the exact constituent payments, applied fee rule version, and bank UTR.
2. **Preventing Double-Counting:** Isolating **Level A** contracted MDR fee leakage (`expected_fee` vs `actual_fee`) from **Level B** bank payout variance (`expected_bank_credit` using *reported* gateway fees vs `actual_bank_deposit`).
3. **Pending vs. Missing Accuracy:** Using an `Asia/Kolkata` business-day calendar (`business_holidays` + weekends) so unsettled batches still inside their T+2 window stay `PENDING` rather than raising false alarms, while preserving historical run snapshots when late bank statements arrive.
4. **Safe Rule Changes & Immutable Audits:** Letting analysts simulate fee/tolerance changes against a historical snapshot without altering active rules (**Rule Replay**), and logging every manual exception resolution/reopen via a PostgreSQL database trigger without modifying calculated financial variances.

---

## Solution & Engineering Approach

1. **Exact Paise Arithmetic:** All rupee amounts are parsed with Python `Decimal` (rejecting commas, scientific notation, and `> 2` decimal places) and stored as exact integer **paise (`BIGINT`)** in PostgreSQL to eliminate floating-point drift.
2. **Atomic Three-Feed CSV Ingestion (`import_service.py`):**
   - Validates schemas and rows before commit via a **Preview → Confirm** workflow.
   - Prevents duplicate ingestion via SHA-256 `file_hash`, quarantines invalid rows (`import_quarantine_rows`) and `source_entry_id` payload conflicts, while preserving distinct `source_entry_id` rows that share a business `payment_reference` so true duplicates are caught.
3. **Database-First Two-Level Reconciliation (`CALL run_reconciliation` in PL/pgSQL):**
   - **Level A (Ledger ↔ Gateway):** Uses `CTEs`, `FULL OUTER JOIN`, `COUNT(*) OVER`, `ROW_NUMBER() OVER`, and `SUM() OVER` on `(merchant_id, gateway, norm_payment_ref)`—never matching solely on amount. Evaluates precedence-ordered MDR rules (`fn_match_rule_entry`) and detects `FEE_VARIANCE`, `AMOUNT_MISMATCH`, `REFUND_MISMATCH`, `MISSING_IN_GATEWAY`, `MISSING_IN_LEDGER`, and `AMBIGUOUS_DUPLICATE`.
   - **Level B (Gateway Batch ↔ Bank Statement):** Rolls up gateway gross, fee, refund, and signed adjustments per batch, maps missing `settlement_batch_id` values from `bank_reference` prefixes (`fn_normalize_batch_ref`), calculates due dates (`fn_add_business_days`), and classifies `MATCHED`, `MATCHED_LATE`, `SHORT_SETTLEMENT`, `OVER_SETTLEMENT`, `PENDING`, `MISSING_IN_BANK`, `DUPLICATE_DEPOSIT`, `BANK_ONLY_CREDIT`, and `AMBIGUOUS_BATCH`.
4. **Non-Mutating Rule Replay (`POST /api/rules/replay`):** Runs draft rules through the exact production `run_reconciliation` procedure against a fixed baseline snapshot inside a **rolled-back PostgreSQL transaction**, returning exact transitions and ₹ deltas without modifying official state.
5. **Trigger-Maintained Exception Audit & Separate DB Roles:** PostgreSQL trigger `trg_exception_status_audit` logs every status transition (`CREATED`, `STATUS_CHANGED`, `RESOLVED`, `REOPENED`) with actor, timestamp, and mandatory reason; runtime connections use a least-privilege role (`ledgerline_app`) blocked from DDL (`ledgerline_migrator` owns migrations).
6. **Independent Excel Control Workbook:** Exports and includes a 7-sheet formatted `.xlsx` workbook using Excel Tables, `SUMIFS`, `XLOOKUP` (`_xlfn.XLOOKUP`), `COUNTIFS`, conditional formatting, and Power Query M scripts that tie source totals directly to reconciled totals.

---

## System Architecture

```mermaid
flowchart LR
    B["Browser (React 19 + TypeScript + Recharts)"] -->|Same-Origin HTTPS + HttpOnly Session + X-CSRF-Token| API["FastAPI Backend (Python 3.13 + Pydantic v2 + Uvicorn)"]
    CLI["CLI / Scheduler (reconcile_job.py / scheduler.py)"] -->|Reuses Service Layer| API
    API -->|psycopg 3 Pool| DB[("PostgreSQL 16+")]
    MIG["Migration Runner (migrate.py)"] -->|DDL Role| DB
    API -->|Password Reset SMTP| SMTP["Mailpit (Local) / TLS SMTP (Cloud)"]

    subgraph DB["PostgreSQL Reconciliation & Audit Core"]
        direction TB
        SRC["payments_ledger | gateway_settlements | bank_statements | import_quarantine_rows"]
        PROC["PL/pgSQL CALL run_reconciliation() — Level A & Level B"]
        FN["SQL Functions: fn_expected_fee_paise, fn_add_business_days, fn_match_rule_entry"]
        TRG["Trigger trg_exception_status_audit -> exception_audit_events"]
    end
```

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, TypeScript, Vite 6, Recharts, Lucide React, Responsive CSS (`tabular-nums`, `prefers-reduced-motion`) |
| **Backend** | Python 3.13, FastAPI, Pydantic v2, `pydantic-settings`, `psycopg` 3 + `psycopg_pool`, `uvicorn` |
| **Database** | PostgreSQL 16+ (deployed on Neon Postgres 18), SQL, PL/pgSQL stored procedures, window functions, triggers, covering `INCLUDE` indexes |
| **Security & Auth** | Argon2id (`argon2-cffi`), revocable server-side sessions (`HttpOnly`, `SameSite=Lax`, `Secure` in prod), HMAC-SHA256 CSRF, Origin/Referer checks, DB rate limiting (`429`), SMTP reset tokens, CSV/XLSX formula-injection sanitization |
| **Excel & BI** | `openpyxl`, Excel Tables, `SUMIFS`, `XLOOKUP`, `COUNTIFS`, conditional formatting, Power Query M scripts, PivotTable guide |
| **Testing & DevOps** | `pytest`, `httpx`, Playwright (Chromium), Docker multi-stage build, Docker Compose, Render (`render.yaml`), GitHub Actions CI |

---

## Application Screenshots

### Overview Dashboard & Finance Reconciliation Bridge
Displays KPI match rates with explicit denominators, the zero-double-counting Finance Bridge, gateway expected-vs-actual chart, daily gross/fee trend, and exception exposure breakdown.

![Overview Dashboard](docs/screenshots/03-dashboard-overview.png)

### Level A Payment Matching & Level B ₹5 Shortfall Traceability
Drills from batch `BATCH-RZP-20261110-01` (`-₹5.00` shortfall) down to constituent payments `RZP-PAY-1001` (`₹600`) and `RZP-PAY-1002` (`₹400`), contracted fee rule `v1`, and bank statement `BNK-HERO-001` (`₹875`).

![Level A Payment Reconciliation](docs/screenshots/05-payments-reconciliation-level-a.png)

![Level B Hero 5 INR Shortfall Traceability](docs/screenshots/06-settlements-hero-5rs-shortfall.png)

### Data Imports, Quarantine & Exception Audit Timeline
Validates CSVs with row-level preview/quarantine diagnostics and tracks exception reviews with mandatory resolve/reopen reasons captured by PostgreSQL triggers.

![Data Imports Preview and History](docs/screenshots/04-imports-preview-and-history.png)

![Exception Queue and Audit Timeline](docs/screenshots/07-exceptions-and-audit-timeline.png)

### Rule Replay Simulator, Run History & Excel/CSV Reports
Simulates draft fee/tolerance changes without mutating official state, preserves `PENDING` snapshots across late bank arrivals, and exports formula-safe CSV/XLSX deliverables.

![Rules and Rule Replay Simulator](docs/screenshots/08-rules-and-rule-replay.png)

![Runs History and Late Statement Arrival](docs/screenshots/09-runs-history-and-late-arrival.png)

![Reports and Excel Downloads](docs/screenshots/10-reports-and-excel.png)

### Auth, Account Security, Mailpit Reset & Mobile View

| Login | Register |
| :---: | :---: |
| ![Login](docs/screenshots/01-login.png) | ![Register](docs/screenshots/02-register.png) |

| Account & Session Security | Mailpit Reset Email (Local Dev) | Mobile Layout (`390×844`) |
| :---: | :---: | :---: |
| ![Account Settings](docs/screenshots/11-account-settings.png) | ![Mailpit Inbox](docs/screenshots/13-mailpit-reset-email.png) | ![Mobile Dashboard](docs/screenshots/12-mobile-dashboard.png) |

---

## Running on Another Machine or Cloud (Docker & Non-Docker Alternatives)

Whether you run this repository on another machine with Docker, without Docker, or 100% in the cloud from GitHub, all three paths are supported out of the box:

### Option 1: Running With Docker on Any Machine or Cloud VM
On any Linux, macOS, or Windows machine with **Docker** and **Docker Compose** installed:

```bash
git clone https://github.com/SrijanSingh2006/Leadgerline.git
cd Leadgerline
cp .env.example .env
docker compose up --build -d
```

- **App URL (Frontend + API):** `http://localhost:8000`
- **Mailpit Email UI:** `http://localhost:8025`
- **What Docker Compose starts (5 services in [docker-compose.yml](docker-compose.yml)):**
  1. `postgres` — PostgreSQL 16 + [00-roles.sql](docker/postgres-init/00-roles.sql) creating `ledgerline_migrator` & non-DDL `ledgerline_app`.
  2. `mailpit` — Local SMTP capture (`1025`) + inbox UI (`8025`).
  3. `migrate` — Applies [migrations/](migrations) once and exits cleanly.
  4. `app` — Multi-stage [Dockerfile](Dockerfile) serving built React SPA + FastAPI on port `8000`.
  5. `scheduler` — Periodic reconciliation job (`python -m app.jobs.scheduler`).
- **Useful commands:** `docker compose ps`, `docker compose logs -f app`, `docker compose down -v`.

### Option 2: Best Alternative When Not Running Locally (GitHub → Cloud Deployment Without Local Docker)
This is how the live URL https://ledgerline-jygl.onrender.com runs directly from GitHub with zero local machine dependency:

1. **Application Server (`app` replacement):** Connect the GitHub repo to **Render** (`render.yaml` / `Dockerfile` runtime). Render builds the multi-stage [Dockerfile](Dockerfile) in Render's cloud builders (no Docker needed on your laptop) and launches [scripts/render_start.sh](scripts/render_start.sh) (`python app/jobs/migrate.py` + `uvicorn` with `--proxy-headers`).
2. **PostgreSQL Database (`postgres` replacement):** Use a managed **Neon PostgreSQL 16+** database (`https://neon.tech`, free tier) and set `DATABASE_URL` and `MIGRATION_DATABASE_URL` in Render environment variables.
3. **Scheduled Runs (`scheduler` replacement):** Without a local machine running, schedule `python backend/app/jobs/reconcile_job.py` using either a **Render Cron Job** or a **GitHub Actions `schedule` (`cron`)** workflow passing `DATABASE_URL` via GitHub Secrets.
4. **Password Reset Email (`mailpit` replacement):** Configure production TLS SMTP env vars (`SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USE_TLS=true`, `SMTP_USERNAME`, `SMTP_PASSWORD`) using Brevo, Resend, or an SMTP relay.
5. **One-Click Blueprint Deploy:** `https://render.com/deploy?repo=https://github.com/SrijanSingh2006/Leadgerline`

### Option 3: Running on Another Windows / Linux / macOS Machine Without Docker
If Docker is unavailable on the target machine, run the entire stack natively:

- **Windows (One-Command Automatic Launcher):**
  ```powershell
  git clone https://github.com/SrijanSingh2006/Leadgerline.git
  cd Leadgerline
  powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1
  # Add -WithScheduler to also run the background reconciliation scheduler:
  powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1 -WithScheduler
  ```
  Automatically installs/uses portable PostgreSQL 16 + Mailpit under `%LOCALAPPDATA%\ledgerline-tools`, creates `.env`, runs migrations, builds the React frontend, and starts `http://127.0.0.1:8000` + Mailpit `http://127.0.0.1:8025`.

- **Linux / macOS (Native PostgreSQL 16+, Python 3.11+, Node 20+):**
  ```bash
  git clone https://github.com/SrijanSingh2006/Leadgerline.git
  cd Leadgerline
  cp .env.example .env   # Configure DATABASE_URL & MIGRATION_DATABASE_URL for local Postgres
  cd frontend && npm install && npm run build && cd ..
  pip install -r backend/requirements.txt
  chmod +x scripts/start_local.sh && ./scripts/start_local.sh
  ```

---

## Verification, Security Audits & 100k SQL Benchmark

| Check | Command / Scope | Verified Result |
| --- | --- | --- |
| **Backend, DB & Security Tests** | `cd backend && python -m pytest -p no:cacheprovider -q` | **13 passed (`7.97s`)** — runtime role DDL restriction, Argon2id, CSRF/Origin checks, `429` rate limits, Mailpit password reset/expiry/reuse, cross-workspace isolation, CSV quarantine/conflicts, ₹5 shortfall & late statement arrival, `409` concurrency lock, non-mutating Rule Replay, trigger audit trail, formula escaping, 100% accuracy / 0 false matches on labeled cases |
| **Playwright Browser E2E** | Local (`e2e/test_browser_e2e.py`) & Live (`https://ledgerline-jygl.onrender.com`) | **Passed (`5.39s` local; all 12 flows passed on live Render)** — 0 JS page errors, 0 HTTP 5xx errors, desktop + mobile (`390×844`), Recharts SVGs, `.xlsx`/`.csv` downloads |
| **Frontend Build** | `cd frontend && npm run typecheck && npm run build` | **0 TypeScript errors**, production bundle built |
| **100k PostgreSQL Benchmark** | `python scripts/benchmark_sql.py --rows 100000 --runs 5` | **Before:** `1,492.33 ms` median (`Seq Scan` + `13.16 MB` disk sorts) → **After:** `549.90 ms` median (**2.71× faster / -63.2%**, dual `Index Only Scan`, `Heap Fetches: 0`, `temp read=0 written=0`) |
| **Dependency Audits** | `cd frontend && npm audit`; OSV PyPI check on `backend/requirements.txt` | **Frontend:** `0` vulnerabilities (`113` packages). **Backend:** Upgraded `python-dotenv` `1.2.1 → 1.2.4` (`GHSA-mf9w-mj56-hr94`), re-audited **`0` vulnerabilities** (`11` packages) |

---

## Repository Structure & Documentation

```text
.
├── .github/workflows/ci.yml   # Automated CI: Postgres 16 migrations, pytest, Playwright E2E, audits
├── backend/                   # FastAPI app, services, routers, CLI jobs & pytest suite
├── migrations/                # Versioned SQL & PL/pgSQL migrations (0001..0005)
├── frontend/                  # React 19 + TypeScript + Vite + Recharts SPA
├── e2e/                       # Playwright desktop & mobile E2E test suite
├── excel/                     # 7-sheet Control Workbook (.xlsx), Power Query M scripts & PivotTable guide
├── sample_data/               # CSV templates & deterministic synthetic demo feeds
├── scripts/                   # Docker-free runners, Render startup script, 100k benchmark & data generator
├── docs/                      # ER diagram, data dictionary, stakeholder brief, audit report & screenshots
├── Dockerfile                 # Multi-stage build serving built SPA + FastAPI
├── docker-compose.yml         # Full 5-container stack (Postgres, Mailpit, Migrate, App, Scheduler)
├── render.yaml                # Render Blueprint deployment spec
└── .env.example               # Environment variables template
```

- [Entity-Relationship Diagram](docs/er-diagram.md) • [Data Dictionary](docs/data-dictionary.md) • [Source-to-Target Mapping](docs/source-to-target-mapping.md)
- [Business Rules & KPIs](docs/business-rules-and-kpis.md) • [Simulated Stakeholder Brief](docs/stakeholder-brief.md) • [UAT & Runbook](docs/uat-and-handoff.md)
- [3-Minute Demo Script](docs/demo-script-3min.md) • [100k SQL Benchmark](docs/performance-benchmark.md) • [Security & Audit Report](docs/security-and-audit-report.md)
- [Acceptance Matrix](docs/acceptance-matrix.md) • [Excel & Power Query Guide](excel/README_Excel_Setup.md) • [Resume Bullets](docs/resume-bullets.md)
