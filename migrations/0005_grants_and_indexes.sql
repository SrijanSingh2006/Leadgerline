-- Migration 0005: Analytical Views, Performance Indexes, and Runtime Role Grants

-- 1. Analytical SQL View showcasing window functions for Daily Gateway Exposure & Cumulative Leakage
CREATE OR REPLACE VIEW vw_daily_gateway_reconciliation AS
SELECT
    rpr.workspace_id,
    rpr.run_id,
    rpr.payment_date,
    rpr.gateway,
    COUNT(*) AS total_payments,
    COUNT(*) FILTER (WHERE rpr.primary_status = 'MATCHED') AS matched_payments,
    SUM(rpr.ledger_gross_paise) AS ledger_gross_paise,
    SUM(rpr.gw_gross_paise) AS gw_gross_paise,
    SUM(rpr.expected_fee_paise) AS expected_fee_paise,
    SUM(rpr.actual_fee_paise) AS actual_fee_paise,
    SUM(rpr.fee_variance_paise) AS net_fee_variance_paise,
    SUM(SUM(rpr.ledger_gross_paise)) OVER (
        PARTITION BY rpr.workspace_id, rpr.run_id, rpr.gateway
        ORDER BY rpr.payment_date
    ) AS cumulative_ledger_gross_paise
FROM reconciliation_payment_results rpr
GROUP BY rpr.workspace_id, rpr.run_id, rpr.payment_date, rpr.gateway;

-- 2. Tuned Indexes (Composite / Covering / Partial)
-- Verified via scripts/benchmark_sql.py with EXPLAIN (ANALYZE, BUFFERS)
CREATE INDEX idx_ledger_ws_key_date
    ON payments_ledger (workspace_id, merchant_id, gateway, norm_payment_ref, payment_date)
    INCLUDE (gross_paise, refund_paise, payment_channel, import_batch_id);

CREATE INDEX idx_gw_ws_key_date
    ON gateway_settlements (workspace_id, merchant_id, gateway, norm_payment_ref, payment_date)
    INCLUDE (gross_paise, fee_paise, refund_paise, adjustment_paise, norm_batch_ref, import_batch_id);

CREATE INDEX idx_gw_ws_batch
    ON gateway_settlements (workspace_id, merchant_id, gateway, norm_batch_ref, payment_date);

CREATE INDEX idx_bank_ws_batch_date
    ON bank_statements (workspace_id, merchant_id, gateway, norm_batch_ref, posting_date)
    INCLUDE (deposit_paise, import_batch_id);

CREATE INDEX idx_rpr_run_status_gateway
    ON reconciliation_payment_results (run_id, primary_status, gateway, payment_date);

CREATE INDEX idx_rsr_run_status_gateway
    ON reconciliation_settlement_results (run_id, primary_status, gateway, batch_payment_date);

CREATE INDEX idx_exceptions_ws_run_review
    ON exceptions (workspace_id, run_id, review_status, level, exposure_paise DESC);

CREATE INDEX idx_audit_exception_created
    ON exception_audit_events (exception_id, created_at ASC);

-- 3. Grant least-privilege DML + EXECUTE permissions to runtime role (ledgerline_app)
-- If the role exists in PostgreSQL, grant strictly non-DDL runtime privileges.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledgerline_app') THEN
        GRANT USAGE ON SCHEMA public TO ledgerline_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ledgerline_app;
        -- Restrict schema_migrations to read-only for runtime role
        REVOKE INSERT, UPDATE, DELETE ON TABLE schema_migrations FROM ledgerline_app;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ledgerline_app;
        GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO ledgerline_app;
        GRANT EXECUTE ON ALL PROCEDURES IN SCHEMA public TO ledgerline_app;
        ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ledgerline_app;
        ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO ledgerline_app;
    END IF;
END;
$$;
