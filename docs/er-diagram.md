# Ledgerline Entity-Relationship Diagram & Schema Architecture

All tables reside in PostgreSQL 16+ under `public`, owned by the migration role (`ledgerline_migrator`) with least-privilege DML + `EXECUTE` grants assigned to the runtime role (`ledgerline_app`). Every domain table enforces tenant isolation via `workspace_id` foreign keys.

```mermaid
erDiagram
    users ||--o{ workspaces : owns
    users ||--o{ workspace_members : belongs
    workspaces ||--o{ workspace_members : contains
    users ||--o{ user_sessions : authenticates
    workspaces ||--o{ user_sessions : scopes
    users ||--o{ password_reset_tokens : requests

    workspaces ||--o{ business_holidays : configures
    workspaces ||--o{ rule_versions : versions
    rule_versions ||--|{ rule_entries : defines

    workspaces ||--o{ import_batches : ingests
    import_batches ||--o{ import_quarantine_rows : quarantines
    import_batches ||--o{ payments_ledger : loads
    import_batches ||--o{ gateway_settlements : loads
    import_batches ||--o{ bank_statements : loads

    workspaces ||--o{ reconciliation_runs : executes
    rule_versions ||--o{ reconciliation_runs : applies
    reconciliation_runs ||--o{ reconciliation_payment_results : produces_level_a
    reconciliation_runs ||--o{ reconciliation_settlement_results : produces_level_b

    reconciliation_payment_results ||--o| exceptions : raises_payment_break
    reconciliation_settlement_results ||--o| exceptions : raises_settlement_break
    exceptions ||--o{ exception_audit_events : trigger_logs
```

## Key Relational & Integrity Guarantees

1. **Tenant Ownership:** `workspaces.id` is carried across imports, source feeds, rules, runs, results, exceptions, and audit logs. Server handlers always bind `workspace_id` from the validated `user_sessions` record — never from client payloads.
2. **Idempotent Provenance:** `(workspace_id, source_entry_id)` unique constraints on `payments_ledger` and `gateway_settlements` and `(workspace_id, bank_entry_id)` on `bank_statements` prevent duplicate overwrites while `row_fingerprint` detects conflicting payloads for the same ID.
3. **Preserved Business Duplicates:** Distinct `source_entry_id` values sharing `(merchant_id, gateway, norm_payment_ref)` are intentionally allowed so Level A SQL window functions (`COUNT(*) OVER`) detect true business duplicates (`AMBIGUOUS_DUPLICATE`).
4. **Concurrency Control:** Partial unique index `uq_recon_running_per_workspace` (`WHERE status = 'RUNNING'`) plus `pg_advisory_xact_lock` inside `run_reconciliation` prevents overlapping official runs per workspace.
5. **Immutable Audit Trail:** Trigger `trg_exception_status_audit` fires `AFTER INSERT OR UPDATE OF review_status` on `exceptions`, writing actor identity, old/new status, timestamp, and mandatory resolution/reopen reason to `exception_audit_events` while leaving calculated variance untouched.
