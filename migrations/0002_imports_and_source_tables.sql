-- Migration 0002: Import Batches, Quarantine Rows, and Three Source Feeds

CREATE TABLE import_batches (
    id BIGSERIAL PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_hash CHAR(64) NOT NULL,
    status TEXT NOT NULL DEFAULT 'PREVIEW',
    total_rows INTEGER NOT NULL DEFAULT 0,
    accepted_rows INTEGER NOT NULL DEFAULT 0,
    rejected_rows INTEGER NOT NULL DEFAULT 0,
    conflict_rows INTEGER NOT NULL DEFAULT 0,
    duplicate_in_file_rows INTEGER NOT NULL DEFAULT 0,
    preview_payload JSONB,
    error_summary TEXT,
    uploaded_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    committed_at TIMESTAMPTZ,
    CONSTRAINT chk_import_source_type CHECK (source_type IN ('payments_ledger', 'gateway_settlements', 'bank_statements')),
    CONSTRAINT chk_import_status CHECK (status IN ('PREVIEW', 'COMMITTED', 'REJECTED', 'CANCELLED', 'FAILED')),
    CONSTRAINT chk_import_counts_nonneg CHECK (
        total_rows >= 0 AND accepted_rows >= 0 AND rejected_rows >= 0 AND conflict_rows >= 0
    )
);

CREATE INDEX idx_import_batches_ws_hash ON import_batches (workspace_id, source_type, file_hash) WHERE status = 'COMMITTED';
CREATE INDEX idx_import_batches_ws_created ON import_batches (workspace_id, created_at DESC);

CREATE TABLE import_quarantine_rows (
    id BIGSERIAL PRIMARY KEY,
    import_batch_id BIGINT NOT NULL REFERENCES import_batches(id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    row_number INTEGER NOT NULL,
    source_entry_id TEXT,
    error_code TEXT NOT NULL,
    quarantine_reason TEXT NOT NULL,
    raw_payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_quarantine_batch ON import_quarantine_rows (import_batch_id, row_number);

-- Source Feed 1: Internal Payments Ledger
CREATE TABLE payments_ledger (
    id BIGSERIAL PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    import_batch_id BIGINT NOT NULL REFERENCES import_batches(id) ON DELETE RESTRICT,
    source_entry_id TEXT NOT NULL,
    merchant_id TEXT NOT NULL,
    gateway TEXT NOT NULL,
    payment_reference TEXT NOT NULL,
    norm_payment_ref TEXT NOT NULL,
    payment_date DATE NOT NULL,
    payment_channel TEXT NOT NULL,
    gross_paise BIGINT NOT NULL,
    refund_paise BIGINT NOT NULL DEFAULT 0,
    currency CHAR(3) NOT NULL DEFAULT 'INR',
    row_fingerprint CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ledger_ws_source_id UNIQUE (workspace_id, source_entry_id),
    CONSTRAINT chk_ledger_gross_pos CHECK (gross_paise > 0),
    CONSTRAINT chk_ledger_refund_nonneg CHECK (refund_paise >= 0),
    CONSTRAINT chk_ledger_currency CHECK (currency = 'INR'),
    CONSTRAINT chk_ledger_channel CHECK (payment_channel IN ('UPI', 'CARD', 'NETBANKING', 'WALLET'))
);

-- Source Feed 2: Payment Gateway Settlement Detail
CREATE TABLE gateway_settlements (
    id BIGSERIAL PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    import_batch_id BIGINT NOT NULL REFERENCES import_batches(id) ON DELETE RESTRICT,
    source_entry_id TEXT NOT NULL,
    merchant_id TEXT NOT NULL,
    gateway TEXT NOT NULL,
    payment_reference TEXT NOT NULL,
    norm_payment_ref TEXT NOT NULL,
    payment_date DATE NOT NULL,
    settlement_batch_id TEXT NOT NULL,
    norm_batch_ref TEXT NOT NULL,
    gross_paise BIGINT NOT NULL,
    fee_paise BIGINT NOT NULL DEFAULT 0,
    refund_paise BIGINT NOT NULL DEFAULT 0,
    adjustment_paise BIGINT NOT NULL DEFAULT 0,
    currency CHAR(3) NOT NULL DEFAULT 'INR',
    row_fingerprint CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_gw_ws_source_id UNIQUE (workspace_id, source_entry_id),
    CONSTRAINT chk_gw_gross_pos CHECK (gross_paise > 0),
    CONSTRAINT chk_gw_fee_nonneg CHECK (fee_paise >= 0),
    CONSTRAINT chk_gw_refund_nonneg CHECK (refund_paise >= 0),
    CONSTRAINT chk_gw_currency CHECK (currency = 'INR')
);

-- Source Feed 3: Bank Statement
CREATE TABLE bank_statements (
    id BIGSERIAL PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    import_batch_id BIGINT NOT NULL REFERENCES import_batches(id) ON DELETE RESTRICT,
    bank_entry_id TEXT NOT NULL,
    merchant_id TEXT NOT NULL,
    gateway TEXT NOT NULL,
    settlement_batch_id TEXT NOT NULL DEFAULT '',
    bank_reference TEXT NOT NULL DEFAULT '',
    norm_batch_ref TEXT NOT NULL,
    mapped_from_bank_ref BOOLEAN NOT NULL DEFAULT FALSE,
    posting_date DATE NOT NULL,
    deposit_paise BIGINT NOT NULL,
    currency CHAR(3) NOT NULL DEFAULT 'INR',
    row_fingerprint CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_bank_ws_entry_id UNIQUE (workspace_id, bank_entry_id),
    CONSTRAINT chk_bank_deposit_nonzero CHECK (deposit_paise <> 0),
    CONSTRAINT chk_bank_currency CHECK (currency = 'INR'),
    CONSTRAINT chk_bank_ref_present CHECK (length(trim(norm_batch_ref)) > 0)
);
