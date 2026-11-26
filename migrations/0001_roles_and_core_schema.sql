-- Migration 0001: Extensions, Schema, Auth, Workspaces, Rules, and Calendar
-- Runs under the migration role (schema owner).

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Schema tracking table (if not already created by migration runner)
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 1. Users
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_users_email_nonempty CHECK (length(trim(email)) > 3),
    CONSTRAINT chk_users_fullname_nonempty CHECK (length(trim(full_name)) >= 2)
);

CREATE UNIQUE INDEX uq_users_email_lower ON users (LOWER(email));

-- 2. Workspaces (multi-tenant isolation boundary)
CREATE TABLE workspaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    owner_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    default_currency CHAR(3) NOT NULL DEFAULT 'INR',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_workspaces_currency CHECK (default_currency = 'INR')
);

CREATE TABLE workspace_members (
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'OWNER',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (workspace_id, user_id),
    CONSTRAINT chk_workspace_member_role CHECK (role IN ('OWNER', 'ANALYST', 'VIEWER'))
);

-- 3. Server-side Revocable Sessions (digest only)
CREATE TABLE user_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    token_digest TEXT NOT NULL UNIQUE,
    csrf_token_digest TEXT NOT NULL,
    user_agent TEXT,
    ip_address TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_user_sessions_user_active ON user_sessions (user_id, expires_at) WHERE revoked_at IS NULL;

-- 4. Single-use Time-Limited Password Reset Tokens
CREATE TABLE password_reset_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_digest TEXT NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_reset_tokens_user_active ON password_reset_tokens (user_id, expires_at) WHERE used_at IS NULL;

-- 5. Rate Limiting Buckets (DB-backed sliding/fixed window)
CREATE TABLE auth_rate_limits (
    bucket_key TEXT PRIMARY KEY,
    attempt_count INTEGER NOT NULL DEFAULT 1,
    window_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    blocked_until TIMESTAMPTZ
);

-- 6. Configurable Business-Day Holiday Calendar
CREATE TABLE business_holidays (
    id BIGSERIAL PRIMARY KEY,
    workspace_id UUID REFERENCES workspaces(id) ON DELETE CASCADE,
    holiday_date DATE NOT NULL,
    description TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (workspace_id, holiday_date)
);

-- Global non-workspace-specific Indian bank/settlement holidays for demo/default calendar
INSERT INTO business_holidays (workspace_id, holiday_date, description) VALUES
    (NULL, DATE '2026-01-26', 'Republic Day (Bank Holiday)'),
    (NULL, DATE '2026-08-15', 'Independence Day (Bank Holiday)'),
    (NULL, DATE '2026-10-02', 'Gandhi Jayanti (Bank Holiday)'),
    (NULL, DATE '2026-11-08', 'Diwali Bank Holiday (Simulated Calendar)'),
    (NULL, DATE '2026-11-24', 'Regional Bank Clearing Holiday (Simulated Calendar)')
ON CONFLICT DO NOTHING;

-- 7. Versioned Business Rules
CREATE TABLE rule_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (workspace_id, version_number),
    CONSTRAINT chk_rule_version_positive CHECK (version_number >= 1)
);

CREATE UNIQUE INDEX uq_rule_versions_active_per_ws ON rule_versions (workspace_id) WHERE is_active = TRUE;

-- Precedence:
--   4: merchant_id != '*' AND gateway != '*' AND payment_channel != '*'
--   3: merchant_id = '*'  AND gateway != '*' AND payment_channel != '*'
--   2: merchant_id = '*'  AND gateway != '*' AND payment_channel = '*'
--   1: merchant_id = '*'  AND gateway = '*'  AND payment_channel = '*'
CREATE TABLE rule_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_version_id UUID NOT NULL REFERENCES rule_versions(id) ON DELETE CASCADE,
    merchant_id TEXT NOT NULL DEFAULT '*',
    gateway TEXT NOT NULL DEFAULT '*',
    payment_channel TEXT NOT NULL DEFAULT '*',
    fee_bps INTEGER NOT NULL DEFAULT 200,
    fixed_fee_paise BIGINT NOT NULL DEFAULT 0,
    amount_tolerance_paise BIGINT NOT NULL DEFAULT 0,
    fee_tolerance_paise BIGINT NOT NULL DEFAULT 100,
    settlement_window_days INTEGER NOT NULL DEFAULT 2,
    priority INTEGER NOT NULL DEFAULT 100,
    notes TEXT NOT NULL DEFAULT '',
    CONSTRAINT chk_fee_bps_range CHECK (fee_bps BETWEEN 0 AND 1500),
    CONSTRAINT chk_fixed_fee_range CHECK (fixed_fee_paise BETWEEN 0 AND 50000),
    CONSTRAINT chk_amount_tol_range CHECK (amount_tolerance_paise BETWEEN 0 AND 10000),
    CONSTRAINT chk_fee_tol_range CHECK (fee_tolerance_paise BETWEEN 0 AND 10000),
    CONSTRAINT chk_settlement_window_range CHECK (settlement_window_days BETWEEN 0 AND 15),
    UNIQUE (rule_version_id, merchant_id, gateway, payment_channel)
);
