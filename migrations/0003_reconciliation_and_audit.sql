-- Migration 0003: Reconciliation Runs, Payment/Settlement Results, Exceptions, Audit Log

CREATE TABLE reconciliation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    rule_version_id UUID NOT NULL REFERENCES rule_versions(id) ON DELETE RESTRICT,
    run_mode TEXT NOT NULL DEFAULT 'MANUAL',
    status TEXT NOT NULL DEFAULT 'RUNNING',
    as_of_date DATE NOT NULL,
    cutoff_ts TIMESTAMPTZ NOT NULL,
    snapshot_max_import_id BIGINT,
    snapshot_manifest JSONB NOT NULL DEFAULT '{}'::jsonb,
    summary_metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    triggered_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    duration_ms INTEGER,
    error_message TEXT,
    CONSTRAINT chk_run_mode CHECK (run_mode IN ('MANUAL', 'SCHEDULED', 'DEMO')),
    CONSTRAINT chk_run_status CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED'))
);

-- Serialize / guard against concurrent RUNNING runs per workspace
CREATE UNIQUE INDEX uq_recon_running_per_workspace
    ON reconciliation_runs (workspace_id) WHERE status = 'RUNNING';
CREATE INDEX idx_recon_runs_ws_started ON reconciliation_runs (workspace_id, started_at DESC);

-- Level A: Ledger-to-Gateway Payment Reconciliation Results
CREATE TABLE reconciliation_payment_results (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    merchant_id TEXT NOT NULL,
    gateway TEXT NOT NULL,
    norm_payment_ref TEXT NOT NULL,
    payment_reference_display TEXT NOT NULL,
    payment_date DATE NOT NULL,
    payment_channel TEXT NOT NULL,
    settlement_batch_id TEXT,
    norm_batch_ref TEXT,
    ledger_entry_id BIGINT REFERENCES payments_ledger(id) ON DELETE SET NULL,
    gateway_entry_id BIGINT REFERENCES gateway_settlements(id) ON DELETE SET NULL,
    ledger_count INTEGER NOT NULL DEFAULT 0,
    gateway_count INTEGER NOT NULL DEFAULT 0,
    ledger_gross_paise BIGINT NOT NULL DEFAULT 0,
    gw_gross_paise BIGINT NOT NULL DEFAULT 0,
    ledger_refund_paise BIGINT NOT NULL DEFAULT 0,
    gw_refund_paise BIGINT NOT NULL DEFAULT 0,
    expected_fee_paise BIGINT NOT NULL DEFAULT 0,
    actual_fee_paise BIGINT NOT NULL DEFAULT 0,
    amount_variance_paise BIGINT NOT NULL DEFAULT 0,
    refund_variance_paise BIGINT NOT NULL DEFAULT 0,
    fee_variance_paise BIGINT NOT NULL DEFAULT 0,
    primary_status TEXT NOT NULL,
    reason_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
    rule_entry_id UUID REFERENCES rule_entries(id) ON DELETE SET NULL,
    candidate_rows JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT chk_payment_primary_status CHECK (
        primary_status IN (
            'MATCHED',
            'AMOUNT_MISMATCH',
            'REFUND_MISMATCH',
            'FEE_VARIANCE',
            'MISSING_IN_GATEWAY',
            'MISSING_IN_LEDGER',
            'AMBIGUOUS_DUPLICATE'
        )
    )
);

-- Level B: Gateway Batch-to-Bank Settlement Reconciliation Results
CREATE TABLE reconciliation_settlement_results (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    merchant_id TEXT NOT NULL,
    gateway TEXT NOT NULL,
    norm_batch_ref TEXT NOT NULL,
    settlement_batch_display TEXT NOT NULL,
    batch_payment_date DATE,
    settlement_due_date DATE,
    bank_posting_date DATE,
    payment_count INTEGER NOT NULL DEFAULT 0,
    gw_gross_paise BIGINT NOT NULL DEFAULT 0,
    gw_fee_paise BIGINT NOT NULL DEFAULT 0,
    gw_refund_paise BIGINT NOT NULL DEFAULT 0,
    gw_adjustment_paise BIGINT NOT NULL DEFAULT 0,
    expected_bank_credit_paise BIGINT NOT NULL DEFAULT 0,
    actual_bank_deposit_paise BIGINT NOT NULL DEFAULT 0,
    bank_variance_paise BIGINT NOT NULL DEFAULT 0,
    bank_entry_count INTEGER NOT NULL DEFAULT 0,
    has_ambiguous_payments BOOLEAN NOT NULL DEFAULT FALSE,
    primary_status TEXT NOT NULL,
    reason_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
    bank_entry_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    CONSTRAINT chk_settlement_primary_status CHECK (
        primary_status IN (
            'MATCHED',
            'MATCHED_LATE',
            'SHORT_SETTLEMENT',
            'OVER_SETTLEMENT',
            'PENDING',
            'MISSING_IN_BANK',
            'BANK_ONLY_CREDIT',
            'DUPLICATE_DEPOSIT',
            'AMBIGUOUS_BATCH'
        )
    )
);

-- Exceptions Queue (review state intentionally separate from immutable calculated variances)
CREATE TABLE exceptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    level TEXT NOT NULL,
    payment_result_id BIGINT REFERENCES reconciliation_payment_results(id) ON DELETE CASCADE,
    settlement_result_id BIGINT REFERENCES reconciliation_settlement_results(id) ON DELETE CASCADE,
    merchant_id TEXT NOT NULL,
    gateway TEXT NOT NULL,
    reference_key TEXT NOT NULL,
    exception_code TEXT NOT NULL,
    reason_summary TEXT NOT NULL,
    signed_variance_paise BIGINT NOT NULL,
    exposure_paise BIGINT NOT NULL,
    age_days INTEGER NOT NULL DEFAULT 0,
    recommendation TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'OPEN',
    latest_reason TEXT NOT NULL DEFAULT '',
    latest_note TEXT NOT NULL DEFAULT '',
    assigned_to UUID REFERENCES users(id) ON DELETE SET NULL,
    resolved_by UUID REFERENCES users(id) ON DELETE SET NULL,
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_exception_level CHECK (level IN ('PAYMENT', 'SETTLEMENT')),
    CONSTRAINT chk_exception_review_status CHECK (review_status IN ('OPEN', 'IN_REVIEW', 'RESOLVED')),
    CONSTRAINT chk_exception_exposure_nonneg CHECK (exposure_paise >= 0),
    CONSTRAINT chk_exception_target_link CHECK (
        (level = 'PAYMENT' AND payment_result_id IS NOT NULL AND settlement_result_id IS NULL) OR
        (level = 'SETTLEMENT' AND settlement_result_id IS NOT NULL AND payment_result_id IS NULL)
    )
);

-- Trigger-maintained Exception Audit Trail
CREATE TABLE exception_audit_events (
    id BIGSERIAL PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    exception_id UUID NOT NULL REFERENCES exceptions(id) ON DELETE CASCADE,
    run_id UUID NOT NULL REFERENCES reconciliation_runs(id) ON DELETE CASCADE,
    actor_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    actor_email TEXT NOT NULL,
    old_status TEXT,
    new_status TEXT NOT NULL,
    action_type TEXT NOT NULL,
    reason TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_audit_action_type CHECK (action_type IN ('CREATED', 'STATUS_CHANGED', 'RESOLVED', 'REOPENED', 'NOTE_UPDATED'))
);
