# Security Controls & Dependency Audit Report

## 1. Implemented Security Controls

| Control Area | Implementation | Verification |
| --- | --- | --- |
| **Password Hashing** | Argon2id (`argon2-cffi`, `time_cost=3`, `memory_cost=65536`, `parallelism=2`) with 10–128 char complexity rules. | `test_register_argon2_login_csrf_origin_logout_and_rate_limit` |
| **Revocable Sessions** | 256-bit random tokens; SHA-256 digests stored in `user_sessions`; `HttpOnly`, `SameSite=Lax`, configurable `COOKIE_SECURE`; session rotation on login & password change; full session revocation on logout, password reset, and explicit revoke. | `test_auth_and_security.py` + Playwright E2E |
| **Rate Limiting** | PostgreSQL-backed `auth_rate_limits` committed independently so 401 failures increment counters reliably; returns HTTP `429` with `Retry-After`. | `test_register_argon2_login_csrf_origin_logout_and_rate_limit` |
| **CSRF & Origin Defense** | Session-bound HMAC-SHA256 `X-CSRF-Token` verified via `hmac.compare_digest` + `Origin`/`Referer` allowlist check on state-changing routes; no wildcard CORS with credentials. | `test_register_argon2_login_csrf_origin_logout_and_rate_limit` |
| **Security Headers & CSP** | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, strict `Content-Security-Policy` (`script-src 'self'`, `object-src 'none'`). | `test_anonymous_access_and_security_headers` |
| **Tenant / Workspace Isolation** | `workspace_id` derived strictly from server-side `user_sessions` on every query across imports, runs, drill-downs, exceptions, rules, audit logs, and downloads. | `test_cross_workspace_isolation` |
| **Least-Privilege DB Roles** | Migration role (`ledgerline_migrator`) owns schema; runtime role (`ledgerline_app`) has `NOSUPERUSER NOCREATEDB NOCREATEROLE` and DML + `EXECUTE` only (blocked from `CREATE TABLE`). | `test_runtime_role_cannot_execute_ddl` |
| **Parameterized SQL & Sort Allowlist** | All SQL parameters bound via psycopg `%s` placeholders; sort columns restricted to `PAYMENT_SORT_COLS`, `SETTLEMENT_SORT_COLS`, and `EXCEPTION_SORT_COLS`. | Code review + pytest |
| **Spreadsheet Formula Injection Guard** | `sanitize_spreadsheet_text()` prefixes `' ` on untrusted CSV/XLSX text fields beginning with `=`, `+`, `-`, `@`, `\t`, `\r` while keeping workbook formulas intact. | `test_reports_match_dashboard_and_sanitize_formula_injection` |
| **Upload & Export Bounds** | `MAX_UPLOAD_BYTES=10MB`, `MAX_UPLOAD_ROWS=100,000`, `MAX_EXPORT_ROWS=100,000`, filename sanitization, UTF-8 enforcement. | `import_service.py` / `report_service.py` |
| **Password Reset Hardening** | Generic response preventing enumeration; random single-use time-limited tokens stored as SHA-256 digests; local Mailpit verification. | `test_mailpit_password_reset_single_use_and_expiry` |

## 2. Dependency Vulnerability Audit Record

### Frontend (`npm audit`)
- **Command:** `npm audit` in `frontend/`
- **Result:** `113 packages`, **`found 0 vulnerabilities`**.

### Backend (`OSV.dev` PyPI Query Against `backend/requirements.txt`)
- **Note on Tooling:** Local Windows `C:\Python313\python.exe` omits the stdlib `venv` module (`ModuleNotFoundError: No module named 'venv'`), so `pip-audit -r` cannot spawn an isolated resolver venv locally. Instead, `pip check` was run and every pinned package in `backend/requirements.txt` was queried directly against the OSV.dev PyPI vulnerability API (`https://api.osv.dev/v1/querybatch`, the same advisory source used by `pip-audit`); CI (`.github/workflows/ci.yml`) also runs `pip-audit -r requirements.txt` on Linux.
- **Initial Finding:** `python-dotenv==1.2.1` flagged for **`GHSA-mf9w-mj56-hr94`** / `PYSEC-2026-2270` (*symlink following in `set_key` fixed in `1.2.2`*).
- **Remediation Applied:** Upgraded `python-dotenv` to **`1.2.4`** in `backend/requirements.txt` and reinstalled.
- **Re-Audit Result:** `Checked packages: 11`, **`Vulns found: []` (0 remaining vulnerabilities)**.

## 3. Local vs. Hosted Production Configuration

- Local demo binds to `127.0.0.1:8000` over HTTP (`COOKIE_SECURE=false`) and routes SMTP to Mailpit (`127.0.0.1:1025`).
- Hosted deployment must terminate HTTPS/TLS at the ingress/reverse proxy, enable `COOKIE_SECURE=true`, supply high-entropy secrets via vault/secret manager, configure authenticated TLS SMTP (`SMTP_USE_TLS=true`), and schedule `pg_dump` encrypted backups.
