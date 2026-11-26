# User Acceptance Criteria, Operational Handoff & Production Runbook

## 1. User Acceptance Criteria (Simulated Engagement Sign-Off)

| UAT ID | Acceptance Criterion | Verified Outcome |
| --- | --- | --- |
| UAT-01 | Three feeds ingest with row-level validation, idempotency, conflict guard, and quarantine visibility. | Verified via `test_imports.py` & UI Imports workflow. |
| UAT-02 | Hero ₹5 shortfall (`₹600 + ₹400 = ₹1,000`, `₹20` fee, `₹100` refund, `₹880` expected vs `₹875` bank) is surfaced and traceable to payments & rule `v1`. | Verified in `test_reconciliation_engine.py` & Playwright E2E. |
| UAT-03 | Pending vs Missing respects `Asia/Kolkata` as-of date and business calendar; late statement updates Run #2 without altering Run #1. | Verified in `test_demo_reconciliation_all_scenarios_and_late_arrival`. |
| UAT-04 | Resolving/reopening exceptions requires a reason, logs DB trigger audit trail, and leaves calculated financial variance immutable. | Verified in `test_exception_workflow_trigger_audit_and_immutable_variance`. |
| UAT-05 | Rule Replay compares draft rules against a fixed snapshot without mutating active rules or official runs. | Verified in `test_rule_replay_compares_draft_without_mutating_active_state`. |
| UAT-06 | Dashboard KPIs, CSV/XLSX downloads, and Excel Control Workbook tie out identically with formula injection neutralized. | Verified in `test_reports_and_excel.py`. |

## 2. Database Maintenance, Backup & Restore Procedures

### Separate Database Privileges
- **Migration Role (`ledgerline_migrator`):** Owns tables, views, triggers, SQL functions, and `run_reconciliation`. Run migrations exclusively via `python app/jobs/migrate.py`.
- **Runtime Role (`ledgerline_app`):** Granted `USAGE`, `SELECT/INSERT/UPDATE/DELETE` (no DDL, no `TRUNCATE`, no `schema_migrations` writes), and `EXECUTE` on procedures/functions. Verified in `test_runtime_role_cannot_execute_ddl`.

### Backup & Restore (PostgreSQL 16)
```bash
# Logical backup (custom compressed format)
pg_dump -h <host> -U ledgerline_migrator -Fc -f ledgerline_$(date +%Y%m%d).dump ledgerline

# Restore into clean DB
pg_restore -h <host> -U postgres --clean --if-exists -d ledgerline ledgerline_YYYYMMDD.dump
```

### Routine Maintenance
```sql
ANALYZE payments_ledger;
ANALYZE gateway_settlements;
ANALYZE bank_statements;
-- Clean up expired rate limit buckets & old revoked sessions periodically:
DELETE FROM auth_rate_limits WHERE blocked_until < NOW() - INTERVAL '1 day';
DELETE FROM user_sessions WHERE expires_at < NOW() - INTERVAL '7 days';
```

## 3. Local Portfolio vs. Hosted Production Security Checklist

| Control | Local Portfolio Setup | Hosted Production Requirement |
| --- | --- | --- |
| Transport & Cookies | HTTP `localhost:8000`, `COOKIE_SECURE=false`, `SameSite=Lax` | Terminate TLS 1.3 via reverse proxy (Nginx/Caddy/ALB), set `COOKIE_SECURE=true`, HSTS header |
| Secrets | `.env` gitignored; local dev secrets | Inject `SESSION_SECRET`, DB URLs, SMTP creds from Secrets Manager / Vault |
| Email / Reset | Mailpit (`127.0.0.1:1025` / `8025`) | Authenticated TLS SMTP (`SMTP_USE_TLS=true`, port 587) with SPF/DKIM/DMARC |
| Concurrency & Scheduling | Single uvicorn + scheduler container | Horizontal app instances behind LB; PostgreSQL `advisory_xact_lock` + partial unique index serialize per-workspace runs |
