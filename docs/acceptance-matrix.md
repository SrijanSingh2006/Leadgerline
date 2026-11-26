# Ledgerline Acceptance & Verification Matrix

| Category | Requirement / Screen / Control | Automated Test or Reproducible Verification | Observed Result |
| --- | --- | --- | --- |
| **Fresh Setup & DB** | Clean migrations, health check, runtime role privileges | `migrate.py`, `test_anonymous_access_and_security_headers`, `test_runtime_role_cannot_execute_ddl` | **PASS** (5 SQL migrations, `CREATE TABLE` blocked for runtime role) |
| **Account Lifecycle** | Register, Argon2id, login, bad creds, 429 rate limit, Mailpit reset, expiry, reuse, password change, logout | `test_auth_and_security.py` + `test_browser_e2e.py` | **PASS** (All auth & Mailpit flows verified) |
| **CSV Ingestion** | Templates, valid/rejected preview, confirm commit, quarantine, idempotent file re-upload, source ID conflict, preserved business duplicates | `test_imports.py` | **PASS** |
| **Financial Correctness** | Exact paise math, ₹5 shortfall (`₹1,000 - ₹20 - ₹100 = ₹880` vs `₹875`), fee leakage, refund/amount diff, ambiguous dup, duplicate deposit, bank-only, pending vs missing, late statement arrival, holiday calendar | `test_demo_reconciliation_all_scenarios_and_late_arrival` | **PASS** |
| **Labeled Evaluation** | Coverage, accuracy, and 0 false matches on independent ground truth (`labeled_recon_cases.json`) | `test_labeled_accuracy.py` | **PASS** (100% coverage, 100% payment & settlement accuracy, 0 false matches) |
| **Operational Workflows** | Runs, concurrency lock (`409`), failed run persistence, CLI scheduled job, non-mutating Rule Replay, exception Resolve/Reopen + DB trigger audit | `test_reconciliation_engine.py`, `test_rule_replay_and_audit.py` | **PASS** |
| **Reporting & Excel** | Dashboard == CSV == XLSX totals, formula injection guard, Tables/`SUMIFS`/`_xlfn.XLOOKUP`/conditional formatting | `test_reports_and_excel.py`, `scripts/build_excel_workbook.py` | **PASS** (Desktop Excel COM refresh unverified locally due to `TYPE_E_CANTLOADLIBRARY`) |
| **Security Controls** | Anonymous block, cross-workspace isolation, CSRF, Origin check, CSP & headers, dependency audit | `test_auth_and_security.py`, `npm audit`, OSV query | **PASS** (0 frontend & 0 backend vulns after `python-dotenv` -> `1.2.4`) |
| **Browser QA** | Playwright E2E signup -> demo load -> chart -> drilldown -> resolve w/ audit -> Rule Replay -> XLSX download -> mobile menu -> logout | `e2e/test_browser_e2e.py` | **PASS** (`5.38s`) |
| **Performance** | 100,000-row PostgreSQL benchmark (`EXPLAIN (ANALYZE, BUFFERS)`) + equivalence check | `scripts/benchmark_sql.py --rows 100000 --runs 5` | **PASS** (`1,492.33 ms` -> `549.90 ms`, 2.71× speedup) |
| **JD Skills Mapping** | SQL window functions (`COUNT OVER`, `ROW_NUMBER`, `SUM OVER`), `FULL OUTER JOIN`, PL/pgSQL `run_reconciliation`, DB audit trigger, Excel control workbook & Power Query M, stakeholder docs | `migrations/0004_*.sql`, `excel/`, `docs/` | **Verified in code & tests** |
