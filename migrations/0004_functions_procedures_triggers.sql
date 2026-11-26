-- Migration 0004: Reusable Business Rule SQL Functions, Audit Trigger, and PL/pgSQL run_reconciliation

-- 1. Reference normalization (retaining raw references in source columns for audit)
CREATE OR REPLACE FUNCTION fn_normalize_ref(p_raw TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT UPPER(REGEXP_REPLACE(COALESCE(TRIM(p_raw), ''), '[^A-Za-z0-9]', '', 'g'));
$$;

-- 2. Explicit batch reference mapping for bank statements
-- If settlement_batch_id is provided, normalize it; otherwise strip standard clearing prefixes
-- (NEFT-, IMPS-, RTGS-, UTR-) from bank_reference and normalize.
CREATE OR REPLACE FUNCTION fn_normalize_batch_ref(p_settlement_batch_id TEXT, p_bank_reference TEXT DEFAULT '')
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN NULLIF(TRIM(COALESCE(p_settlement_batch_id, '')), '') IS NOT NULL THEN
            fn_normalize_ref(p_settlement_batch_id)
        ELSE
            fn_normalize_ref(
                REGEXP_REPLACE(
                    UPPER(TRIM(COALESCE(p_bank_reference, ''))),
                    '^(NEFT|IMPS|RTGS|UTR)[-_:\s]+',
                    ''
                )
            )
    END;
$$;

-- 3. Expected fee calculator (exact integer paise, half-away-from-zero rounding on positive gross)
CREATE OR REPLACE FUNCTION fn_expected_fee_paise(
    p_gross_paise BIGINT,
    p_fee_bps INTEGER,
    p_fixed_fee_paise BIGINT DEFAULT 0
)
RETURNS BIGINT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT ROUND((COALESCE(p_gross_paise, 0)::NUMERIC * COALESCE(p_fee_bps, 0)::NUMERIC) / 10000.0, 0)::BIGINT
         + COALESCE(p_fixed_fee_paise, 0);
$$;

-- 4. Business-day settlement due date calculator skipping weekends and configured holidays
CREATE OR REPLACE FUNCTION fn_add_business_days(
    p_start_date DATE,
    p_business_days INTEGER,
    p_workspace_id UUID
)
RETURNS DATE
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_curr DATE := p_start_date;
    v_added INTEGER := 0;
    v_is_holiday BOOLEAN;
BEGIN
    IF p_start_date IS NULL THEN
        RETURN NULL;
    END IF;

    IF COALESCE(p_business_days, 0) <= 0 THEN
        LOOP
            SELECT EXISTS (
                SELECT 1 FROM business_holidays bh
                WHERE bh.holiday_date = v_curr
                  AND (bh.workspace_id IS NULL OR bh.workspace_id = p_workspace_id)
            ) INTO v_is_holiday;
            EXIT WHEN EXTRACT(ISODOW FROM v_curr) NOT IN (6, 7) AND NOT v_is_holiday;
            v_curr := v_curr + 1;
        END LOOP;
        RETURN v_curr;
    END IF;

    WHILE v_added < p_business_days LOOP
        v_curr := v_curr + 1;
        IF EXTRACT(ISODOW FROM v_curr) IN (6, 7) THEN
            CONTINUE;
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM business_holidays bh
            WHERE bh.holiday_date = v_curr
              AND (bh.workspace_id IS NULL OR bh.workspace_id = p_workspace_id)
        ) INTO v_is_holiday;
        IF NOT v_is_holiday THEN
            v_added := v_added + 1;
        END IF;
    END LOOP;

    RETURN v_curr;
END;
$$;

-- 5. Precedence-based rule entry lookup
CREATE OR REPLACE FUNCTION fn_match_rule_entry(
    p_rule_version_id UUID,
    p_merchant_id TEXT,
    p_gateway TEXT,
    p_payment_channel TEXT
)
RETURNS TABLE (
    rule_entry_id UUID,
    fee_bps INTEGER,
    fixed_fee_paise BIGINT,
    amount_tolerance_paise BIGINT,
    fee_tolerance_paise BIGINT,
    settlement_window_days INTEGER
)
LANGUAGE SQL
STABLE
AS $$
    SELECT
        re.id AS rule_entry_id,
        re.fee_bps,
        re.fixed_fee_paise,
        re.amount_tolerance_paise,
        re.fee_tolerance_paise,
        re.settlement_window_days
    FROM rule_entries re
    WHERE re.rule_version_id = p_rule_version_id
      AND (re.merchant_id = p_merchant_id OR re.merchant_id = '*')
      AND (re.gateway = p_gateway OR re.gateway = '*')
      AND (re.payment_channel = p_payment_channel OR re.payment_channel = '*')
    ORDER BY
        (CASE WHEN re.merchant_id <> '*' THEN 4 ELSE 0 END) +
        (CASE WHEN re.gateway <> '*' THEN 2 ELSE 0 END) +
        (CASE WHEN re.payment_channel <> '*' THEN 1 ELSE 0 END) DESC,
        re.priority ASC,
        re.id ASC
    LIMIT 1;
$$;

-- 6. Database Trigger for Exception Status Audit Trail
CREATE OR REPLACE FUNCTION fn_trg_exception_status_audit()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_actor_id_raw TEXT := NULLIF(current_setting('app.actor_user_id', true), '');
    v_actor_id UUID := NULL;
    v_actor_email TEXT := COALESCE(NULLIF(current_setting('app.actor_email', true), ''), 'system@ledgerline.local');
    v_reason TEXT := COALESCE(NULLIF(TRIM(current_setting('app.audit_reason', true)), ''), NULLIF(TRIM(NEW.latest_reason), ''), '');
    v_note TEXT := COALESCE(NULLIF(TRIM(current_setting('app.audit_note', true)), ''), COALESCE(NEW.latest_note, ''));
    v_action TEXT;
BEGIN
    IF v_actor_id_raw IS NOT NULL THEN
        v_actor_id := v_actor_id_raw::UUID;
    END IF;

    IF TG_OP = 'INSERT' THEN
        INSERT INTO exception_audit_events (
            workspace_id, exception_id, run_id, actor_user_id, actor_email,
            old_status, new_status, action_type, reason, note
        ) VALUES (
            NEW.workspace_id, NEW.id, NEW.run_id, v_actor_id, v_actor_email,
            NULL, NEW.review_status, 'CREATED',
            COALESCE(NULLIF(v_reason, ''), 'Auto-detected during reconciliation run'),
            v_note
        );
        RETURN NEW;
    END IF;

    IF TG_OP = 'UPDATE' AND (OLD.review_status IS DISTINCT FROM NEW.review_status) THEN
        IF NEW.review_status = 'RESOLVED' THEN
            v_action := 'RESOLVED';
            IF v_reason = '' THEN
                RAISE EXCEPTION 'AUDIT_REASON_REQUIRED: A reason is mandatory to resolve an exception.' USING ERRCODE = 'P0002';
            END IF;
        ELSIF OLD.review_status = 'RESOLVED' AND NEW.review_status = 'OPEN' THEN
            v_action := 'REOPENED';
            IF v_reason = '' THEN
                RAISE EXCEPTION 'AUDIT_REASON_REQUIRED: A reason is mandatory to reopen a resolved exception.' USING ERRCODE = 'P0002';
            END IF;
        ELSE
            v_action := 'STATUS_CHANGED';
            IF v_reason = '' THEN
                v_reason := 'Status updated to ' || NEW.review_status;
            END IF;
        END IF;

        INSERT INTO exception_audit_events (
            workspace_id, exception_id, run_id, actor_user_id, actor_email,
            old_status, new_status, action_type, reason, note
        ) VALUES (
            NEW.workspace_id, NEW.id, NEW.run_id, v_actor_id, v_actor_email,
            OLD.review_status, NEW.review_status, v_action, v_reason, v_note
        );
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_exception_status_audit
AFTER INSERT OR UPDATE OF review_status ON exceptions
FOR EACH ROW
EXECUTE FUNCTION fn_trg_exception_status_audit();

-- 7. Core PL/pgSQL Stored Procedure: run_reconciliation
-- Executes Level A (Ledger-to-Gateway) and Level B (Gateway Batch-to-Bank) reconciliation
-- within an advisory-locked workspace snapshot, creates exceptions, and computes summary metrics.
CREATE OR REPLACE PROCEDURE run_reconciliation(
    IN p_workspace_id UUID,
    IN p_rule_version_id UUID,
    IN p_as_of_date DATE,
    IN p_cutoff_ts TIMESTAMPTZ,
    IN p_triggered_by UUID,
    IN p_run_mode TEXT DEFAULT 'MANUAL',
    IN p_snapshot_max_import_id BIGINT DEFAULT NULL,
    INOUT p_run_id UUID DEFAULT NULL
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_started_at TIMESTAMPTZ := clock_timestamp();
    v_completed_at TIMESTAMPTZ;
    v_duration_ms INTEGER;
    v_max_import_id BIGINT;
    v_ledger_cnt INTEGER := 0;
    v_gw_cnt INTEGER := 0;
    v_bank_cnt INTEGER := 0;
    v_rule_ok BOOLEAN := FALSE;
    v_summary JSONB;
    v_manifest JSONB;
BEGIN
    -- Serialize concurrent runs for the same workspace
    PERFORM pg_advisory_xact_lock(hashtext('ledgerline_recon_' || p_workspace_id::TEXT));

    IF EXISTS (
        SELECT 1 FROM reconciliation_runs
        WHERE workspace_id = p_workspace_id AND status = 'RUNNING'
    ) THEN
        RAISE EXCEPTION 'CONCURRENT_RUN_ACTIVE: A reconciliation run is already in progress for this workspace.' USING ERRCODE = 'P0003';
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM rule_versions
        WHERE id = p_rule_version_id AND workspace_id = p_workspace_id
    ) INTO v_rule_ok;

    IF NOT v_rule_ok THEN
        RAISE EXCEPTION 'INVALID_RULE_VERSION: Rule version does not belong to this workspace.' USING ERRCODE = 'P0004';
    END IF;

    SELECT COALESCE(
        p_snapshot_max_import_id,
        MAX(id),
        0
    ) INTO v_max_import_id
    FROM import_batches
    WHERE workspace_id = p_workspace_id
      AND status = 'COMMITTED'
      AND committed_at <= p_cutoff_ts;

    SELECT COUNT(*) INTO v_ledger_cnt
    FROM payments_ledger pl
    JOIN import_batches ib ON ib.id = pl.import_batch_id
    WHERE pl.workspace_id = p_workspace_id
      AND ib.status = 'COMMITTED'
      AND ib.committed_at <= p_cutoff_ts
      AND ib.id <= v_max_import_id
      AND pl.payment_date <= p_as_of_date;

    SELECT COUNT(*) INTO v_gw_cnt
    FROM gateway_settlements gs
    JOIN import_batches ib ON ib.id = gs.import_batch_id
    WHERE gs.workspace_id = p_workspace_id
      AND ib.status = 'COMMITTED'
      AND ib.committed_at <= p_cutoff_ts
      AND ib.id <= v_max_import_id
      AND gs.payment_date <= p_as_of_date;

    SELECT COUNT(*) INTO v_bank_cnt
    FROM bank_statements bs
    JOIN import_batches ib ON ib.id = bs.import_batch_id
    WHERE bs.workspace_id = p_workspace_id
      AND ib.status = 'COMMITTED'
      AND ib.committed_at <= p_cutoff_ts
      AND ib.id <= v_max_import_id
      AND bs.posting_date <= p_as_of_date;

    IF v_ledger_cnt = 0 OR v_gw_cnt = 0 OR v_bank_cnt = 0 THEN
        RAISE EXCEPTION 'MISSING_REQUIRED_FEEDS: All three feeds (payments_ledger=%, gateway_settlements=%, bank_statements=%) must have committed rows up to cutoff % and as-of date %.',
            v_ledger_cnt, v_gw_cnt, v_bank_cnt, p_cutoff_ts, p_as_of_date
            USING ERRCODE = 'P0005';
    END IF;

    v_manifest := jsonb_build_object(
        'max_import_id', v_max_import_id,
        'ledger_rows', v_ledger_cnt,
        'gateway_rows', v_gw_cnt,
        'bank_rows', v_bank_cnt,
        'as_of_date', p_as_of_date,
        'cutoff_ts', p_cutoff_ts
    );

    INSERT INTO reconciliation_runs (
        workspace_id, rule_version_id, run_mode, status,
        as_of_date, cutoff_ts, snapshot_max_import_id, snapshot_manifest,
        triggered_by, started_at
    ) VALUES (
        p_workspace_id, p_rule_version_id, p_run_mode, 'RUNNING',
        p_as_of_date, p_cutoff_ts, v_max_import_id, v_manifest,
        p_triggered_by, v_started_at
    ) RETURNING id INTO p_run_id;

    -- =========================================================================
    -- LEVEL A: Ledger-to-Gateway Payment Matching
    -- Uses CTEs, FULL OUTER JOIN, COUNT() OVER, ROW_NUMBER() OVER, SUM() OVER
    -- =========================================================================
    WITH committed_imports AS (
        SELECT id
        FROM import_batches
        WHERE workspace_id = p_workspace_id
          AND status = 'COMMITTED'
          AND committed_at <= p_cutoff_ts
          AND id <= v_max_import_id
    ),
    ledger_annotated AS (
        SELECT
            pl.*,
            COUNT(*) OVER (PARTITION BY pl.merchant_id, pl.gateway, pl.norm_payment_ref) AS key_cnt,
            ROW_NUMBER() OVER (PARTITION BY pl.merchant_id, pl.gateway, pl.norm_payment_ref ORDER BY pl.payment_date, pl.id) AS key_rn,
            SUM(pl.gross_paise) OVER (PARTITION BY pl.merchant_id, pl.gateway, pl.payment_date) AS daily_gw_gross
        FROM payments_ledger pl
        JOIN committed_imports ci ON ci.id = pl.import_batch_id
        WHERE pl.workspace_id = p_workspace_id
          AND pl.payment_date <= p_as_of_date
    ),
    ledger_grouped AS (
        SELECT
            merchant_id,
            gateway,
            norm_payment_ref,
            MAX(payment_reference) AS payment_reference_display,
            MIN(payment_date) AS payment_date,
            MAX(payment_channel) AS payment_channel,
            MAX(key_cnt)::INTEGER AS ledger_count,
            CASE WHEN MAX(key_cnt) = 1 THEN MAX(id) ELSE NULL END AS single_id,
            SUM(gross_paise)::BIGINT AS total_gross_paise,
            SUM(refund_paise)::BIGINT AS total_refund_paise,
            jsonb_agg(
                jsonb_build_object(
                    'id', id,
                    'source_entry_id', source_entry_id,
                    'payment_reference', payment_reference,
                    'payment_date', payment_date,
                    'payment_channel', payment_channel,
                    'gross_paise', gross_paise,
                    'refund_paise', refund_paise
                ) ORDER BY id
            ) AS rows_json
        FROM ledger_annotated
        GROUP BY merchant_id, gateway, norm_payment_ref
    ),
    gw_annotated AS (
        SELECT
            gs.*,
            COUNT(*) OVER (PARTITION BY gs.merchant_id, gs.gateway, gs.norm_payment_ref) AS key_cnt,
            ROW_NUMBER() OVER (PARTITION BY gs.merchant_id, gs.gateway, gs.norm_payment_ref ORDER BY gs.payment_date, gs.id) AS key_rn,
            SUM(gs.gross_paise) OVER (PARTITION BY gs.merchant_id, gs.gateway, gs.norm_batch_ref) AS batch_gross_window
        FROM gateway_settlements gs
        JOIN committed_imports ci ON ci.id = gs.import_batch_id
        WHERE gs.workspace_id = p_workspace_id
          AND gs.payment_date <= p_as_of_date
    ),
    gw_grouped AS (
        SELECT
            merchant_id,
            gateway,
            norm_payment_ref,
            MAX(payment_reference) AS payment_reference_display,
            MIN(payment_date) AS payment_date,
            MAX(settlement_batch_id) AS settlement_batch_id,
            MAX(norm_batch_ref) AS norm_batch_ref,
            MAX(key_cnt)::INTEGER AS gateway_count,
            CASE WHEN MAX(key_cnt) = 1 THEN MAX(id) ELSE NULL END AS single_id,
            SUM(gross_paise)::BIGINT AS total_gross_paise,
            SUM(fee_paise)::BIGINT AS total_fee_paise,
            SUM(refund_paise)::BIGINT AS total_refund_paise,
            jsonb_agg(
                jsonb_build_object(
                    'id', id,
                    'source_entry_id', source_entry_id,
                    'payment_reference', payment_reference,
                    'settlement_batch_id', settlement_batch_id,
                    'payment_date', payment_date,
                    'gross_paise', gross_paise,
                    'fee_paise', fee_paise,
                    'refund_paise', refund_paise,
                    'adjustment_paise', adjustment_paise
                ) ORDER BY id
            ) AS rows_json
        FROM gw_annotated
        GROUP BY merchant_id, gateway, norm_payment_ref
    ),
    joined_payments AS (
        SELECT
            COALESCE(l.merchant_id, g.merchant_id) AS merchant_id,
            COALESCE(l.gateway, g.gateway) AS gateway,
            COALESCE(l.norm_payment_ref, g.norm_payment_ref) AS norm_payment_ref,
            COALESCE(l.payment_reference_display, g.payment_reference_display) AS payment_reference_display,
            COALESCE(l.payment_date, g.payment_date) AS payment_date,
            COALESCE(l.payment_channel, 'UPI') AS payment_channel,
            g.settlement_batch_id,
            g.norm_batch_ref,
            l.single_id AS ledger_entry_id,
            g.single_id AS gateway_entry_id,
            COALESCE(l.ledger_count, 0) AS ledger_count,
            COALESCE(g.gateway_count, 0) AS gateway_count,
            COALESCE(l.total_gross_paise, 0) AS ledger_gross_paise,
            COALESCE(g.total_gross_paise, 0) AS gw_gross_paise,
            COALESCE(l.total_refund_paise, 0) AS ledger_refund_paise,
            COALESCE(g.total_refund_paise, 0) AS gw_refund_paise,
            COALESCE(g.total_fee_paise, 0) AS actual_fee_paise,
            rule_match.rule_entry_id,
            rule_match.fee_bps,
            rule_match.fixed_fee_paise,
            rule_match.amount_tolerance_paise,
            rule_match.fee_tolerance_paise,
            CASE
                WHEN COALESCE(g.gateway_count, 0) = 1 AND COALESCE(l.ledger_count, 0) <= 1 THEN
                    fn_expected_fee_paise(
                        COALESCE(g.total_gross_paise, l.total_gross_paise),
                        COALESCE(rule_match.fee_bps, 200),
                        COALESCE(rule_match.fixed_fee_paise, 0)
                    )
                WHEN COALESCE(l.ledger_count, 0) = 1 AND COALESCE(g.gateway_count, 0) = 0 THEN
                    fn_expected_fee_paise(
                        l.total_gross_paise,
                        COALESCE(rule_match.fee_bps, 200),
                        COALESCE(rule_match.fixed_fee_paise, 0)
                    )
                ELSE 0
            END AS expected_fee_paise,
            jsonb_build_object(
                'ledger', COALESCE(l.rows_json, '[]'::jsonb),
                'gateway', COALESCE(g.rows_json, '[]'::jsonb)
            ) AS candidate_rows
        FROM ledger_grouped l
        FULL OUTER JOIN gw_grouped g
          ON l.merchant_id = g.merchant_id
         AND l.gateway = g.gateway
         AND l.norm_payment_ref = g.norm_payment_ref
        LEFT JOIN LATERAL fn_match_rule_entry(
            p_rule_version_id,
            COALESCE(l.merchant_id, g.merchant_id),
            COALESCE(l.gateway, g.gateway),
            COALESCE(l.payment_channel, 'UPI')
        ) AS rule_match ON TRUE
    ),
    classified_payments AS (
        SELECT
            jp.*,
            (jp.gw_gross_paise - jp.ledger_gross_paise) AS amount_variance_paise,
            (jp.gw_refund_paise - jp.ledger_refund_paise) AS refund_variance_paise,
            (jp.actual_fee_paise - jp.expected_fee_paise) AS fee_variance_paise,
            CASE
                WHEN jp.ledger_count > 1 OR jp.gateway_count > 1 THEN 'AMBIGUOUS_DUPLICATE'
                WHEN jp.ledger_count = 1 AND jp.gateway_count = 0 THEN 'MISSING_IN_GATEWAY'
                WHEN jp.ledger_count = 0 AND jp.gateway_count = 1 THEN 'MISSING_IN_LEDGER'
                WHEN ABS(jp.gw_gross_paise - jp.ledger_gross_paise) > COALESCE(jp.amount_tolerance_paise, 0) THEN 'AMOUNT_MISMATCH'
                WHEN ABS(jp.gw_refund_paise - jp.ledger_refund_paise) > COALESCE(jp.amount_tolerance_paise, 0) THEN 'REFUND_MISMATCH'
                WHEN ABS(jp.actual_fee_paise - jp.expected_fee_paise) > COALESCE(jp.fee_tolerance_paise, 100) THEN 'FEE_VARIANCE'
                ELSE 'MATCHED'
            END AS primary_status,
            (
                SELECT COALESCE(jsonb_agg(flag), '[]'::jsonb)
                FROM (
                    SELECT 'DUPLICATE_LEDGER_REF' AS flag WHERE jp.ledger_count > 1
                    UNION ALL
                    SELECT 'DUPLICATE_GATEWAY_REF' WHERE jp.gateway_count > 1
                    UNION ALL
                    SELECT 'GROSS_DIFF' WHERE jp.ledger_count = 1 AND jp.gateway_count = 1 AND ABS(jp.gw_gross_paise - jp.ledger_gross_paise) > COALESCE(jp.amount_tolerance_paise, 0)
                    UNION ALL
                    SELECT 'REFUND_DIFF' WHERE jp.ledger_count = 1 AND jp.gateway_count = 1 AND ABS(jp.gw_refund_paise - jp.ledger_refund_paise) > COALESCE(jp.amount_tolerance_paise, 0)
                    UNION ALL
                    SELECT 'FEE_OVERCHARGE' WHERE jp.ledger_count = 1 AND jp.gateway_count = 1 AND (jp.actual_fee_paise - jp.expected_fee_paise) > COALESCE(jp.fee_tolerance_paise, 100)
                    UNION ALL
                    SELECT 'FEE_UNDERCHARGE' WHERE jp.ledger_count = 1 AND jp.gateway_count = 1 AND (jp.expected_fee_paise - jp.actual_fee_paise) > COALESCE(jp.fee_tolerance_paise, 100)
                ) flags
            ) AS reason_flags
        FROM joined_payments jp
    )
    INSERT INTO reconciliation_payment_results (
        run_id, workspace_id, merchant_id, gateway, norm_payment_ref,
        payment_reference_display, payment_date, payment_channel,
        settlement_batch_id, norm_batch_ref,
        ledger_entry_id, gateway_entry_id, ledger_count, gateway_count,
        ledger_gross_paise, gw_gross_paise, ledger_refund_paise, gw_refund_paise,
        expected_fee_paise, actual_fee_paise,
        amount_variance_paise, refund_variance_paise, fee_variance_paise,
        primary_status, reason_flags, rule_entry_id, candidate_rows
    )
    SELECT
        p_run_id, p_workspace_id, merchant_id, gateway, norm_payment_ref,
        payment_reference_display, payment_date, payment_channel,
        settlement_batch_id, norm_batch_ref,
        ledger_entry_id, gateway_entry_id, ledger_count, gateway_count,
        ledger_gross_paise, gw_gross_paise, ledger_refund_paise, gw_refund_paise,
        expected_fee_paise, actual_fee_paise,
        amount_variance_paise, refund_variance_paise, fee_variance_paise,
        primary_status, reason_flags, rule_entry_id, candidate_rows
    FROM classified_payments;

    -- =========================================================================
    -- LEVEL B: Gateway Batch-to-Bank Settlement Matching
    -- Expected Bank Credit = GW Gross - GW Fee - GW Refund + Signed Adjustment
    -- =========================================================================
    WITH committed_imports AS (
        SELECT id
        FROM import_batches
        WHERE workspace_id = p_workspace_id
          AND status = 'COMMITTED'
          AND committed_at <= p_cutoff_ts
          AND id <= v_max_import_id
    ),
    payment_flags_by_batch AS (
        SELECT
            rpr.merchant_id,
            rpr.gateway,
            fn_normalize_batch_ref(gw_item->>'settlement_batch_id', '') AS norm_batch_ref,
            BOOL_OR(rpr.primary_status = 'AMBIGUOUS_DUPLICATE') AS has_ambiguous_payments,
            BOOL_OR(rpr.primary_status = 'FEE_VARIANCE') AS has_fee_variance_in_batch
        FROM reconciliation_payment_results rpr
        CROSS JOIN LATERAL jsonb_array_elements(rpr.candidate_rows->'gateway') AS gw_item
        WHERE rpr.run_id = p_run_id
          AND NULLIF(TRIM(COALESCE(gw_item->>'settlement_batch_id', '')), '') IS NOT NULL
        GROUP BY rpr.merchant_id, rpr.gateway, fn_normalize_batch_ref(gw_item->>'settlement_batch_id', '')
    ),
    gw_batches AS (
        SELECT
            gs.merchant_id,
            gs.gateway,
            gs.norm_batch_ref,
            MAX(gs.settlement_batch_id) AS settlement_batch_display,
            MAX(gs.payment_date) AS batch_payment_date,
            COUNT(*)::INTEGER AS payment_count,
            SUM(gs.gross_paise)::BIGINT AS gw_gross_paise,
            SUM(gs.fee_paise)::BIGINT AS gw_fee_paise,
            SUM(gs.refund_paise)::BIGINT AS gw_refund_paise,
            SUM(gs.adjustment_paise)::BIGINT AS gw_adjustment_paise,
            (SUM(gs.gross_paise) - SUM(gs.fee_paise) - SUM(gs.refund_paise) + SUM(gs.adjustment_paise))::BIGINT AS expected_bank_credit_paise,
            COALESCE(pfb.has_ambiguous_payments, FALSE) AS has_ambiguous_payments,
            COALESCE(pfb.has_fee_variance_in_batch, FALSE) AS has_fee_variance_in_batch,
            COALESCE(rm.settlement_window_days, 2) AS settlement_window_days,
            COALESCE(rm.amount_tolerance_paise, 0) AS amount_tolerance_paise,
            fn_add_business_days(MAX(gs.payment_date), COALESCE(rm.settlement_window_days, 2), p_workspace_id) AS settlement_due_date
        FROM gateway_settlements gs
        JOIN committed_imports ci ON ci.id = gs.import_batch_id
        LEFT JOIN payment_flags_by_batch pfb
          ON pfb.merchant_id = gs.merchant_id
         AND pfb.gateway = gs.gateway
         AND pfb.norm_batch_ref = gs.norm_batch_ref
        LEFT JOIN LATERAL fn_match_rule_entry(
            p_rule_version_id, gs.merchant_id, gs.gateway, '*'
        ) rm ON TRUE
        WHERE gs.workspace_id = p_workspace_id
          AND gs.payment_date <= p_as_of_date
        GROUP BY gs.merchant_id, gs.gateway, gs.norm_batch_ref,
                 pfb.has_ambiguous_payments, pfb.has_fee_variance_in_batch,
                 rm.settlement_window_days, rm.amount_tolerance_paise
    ),
    bank_annotated AS (
        SELECT
            bs.*,
            COUNT(*) OVER (PARTITION BY bs.merchant_id, bs.gateway, bs.norm_batch_ref) AS bank_key_cnt
        FROM bank_statements bs
        JOIN committed_imports ci ON ci.id = bs.import_batch_id
        WHERE bs.workspace_id = p_workspace_id
          AND bs.posting_date <= p_as_of_date
    ),
    bank_batches AS (
        SELECT
            merchant_id,
            gateway,
            norm_batch_ref,
            MAX(COALESCE(NULLIF(TRIM(settlement_batch_id), ''), bank_reference)) AS bank_batch_display,
            MAX(posting_date) AS bank_posting_date,
            SUM(deposit_paise)::BIGINT AS actual_bank_deposit_paise,
            MAX(bank_key_cnt)::INTEGER AS bank_entry_count,
            BOOL_OR(mapped_from_bank_ref) AS any_mapped_from_bank_ref,
            jsonb_agg(
                jsonb_build_object(
                    'id', id,
                    'bank_entry_id', bank_entry_id,
                    'settlement_batch_id', settlement_batch_id,
                    'bank_reference', bank_reference,
                    'posting_date', posting_date,
                    'deposit_paise', deposit_paise,
                    'mapped_from_bank_ref', mapped_from_bank_ref
                ) ORDER BY posting_date, id
            ) AS bank_entry_ids
        FROM bank_annotated
        GROUP BY merchant_id, gateway, norm_batch_ref
    ),
    joined_batches AS (
        SELECT
            COALESCE(gb.merchant_id, bb.merchant_id) AS merchant_id,
            COALESCE(gb.gateway, bb.gateway) AS gateway,
            COALESCE(gb.norm_batch_ref, bb.norm_batch_ref) AS norm_batch_ref,
            COALESCE(gb.settlement_batch_display, bb.bank_batch_display) AS settlement_batch_display,
            gb.batch_payment_date,
            gb.settlement_due_date,
            bb.bank_posting_date,
            COALESCE(gb.payment_count, 0) AS payment_count,
            COALESCE(gb.gw_gross_paise, 0) AS gw_gross_paise,
            COALESCE(gb.gw_fee_paise, 0) AS gw_fee_paise,
            COALESCE(gb.gw_refund_paise, 0) AS gw_refund_paise,
            COALESCE(gb.gw_adjustment_paise, 0) AS gw_adjustment_paise,
            COALESCE(gb.expected_bank_credit_paise, 0) AS expected_bank_credit_paise,
            COALESCE(bb.actual_bank_deposit_paise, 0) AS actual_bank_deposit_paise,
            (COALESCE(bb.actual_bank_deposit_paise, 0) - COALESCE(gb.expected_bank_credit_paise, 0)) AS bank_variance_paise,
            COALESCE(bb.bank_entry_count, 0) AS bank_entry_count,
            COALESCE(gb.has_ambiguous_payments, FALSE) AS has_ambiguous_payments,
            COALESCE(gb.has_fee_variance_in_batch, FALSE) AS has_fee_variance_in_batch,
            COALESCE(gb.amount_tolerance_paise, 0) AS amount_tolerance_paise,
            COALESCE(bb.any_mapped_from_bank_ref, FALSE) AS any_mapped_from_bank_ref,
            COALESCE(bb.bank_entry_ids, '[]'::jsonb) AS bank_entry_ids,
            (gb.norm_batch_ref IS NOT NULL) AS has_gw_batch
        FROM gw_batches gb
        FULL OUTER JOIN bank_batches bb
          ON gb.merchant_id = bb.merchant_id
         AND gb.gateway = bb.gateway
         AND gb.norm_batch_ref = bb.norm_batch_ref
    ),
    classified_batches AS (
        SELECT
            jb.*,
            CASE
                WHEN NOT jb.has_gw_batch AND jb.bank_entry_count > 0 THEN 'BANK_ONLY_CREDIT'
                WHEN jb.has_ambiguous_payments THEN 'AMBIGUOUS_BATCH'
                WHEN jb.bank_entry_count > 1 THEN 'DUPLICATE_DEPOSIT'
                WHEN jb.bank_entry_count = 0 AND p_as_of_date <= jb.settlement_due_date THEN 'PENDING'
                WHEN jb.bank_entry_count = 0 AND p_as_of_date > jb.settlement_due_date THEN 'MISSING_IN_BANK'
                WHEN jb.bank_variance_paise < -jb.amount_tolerance_paise THEN 'SHORT_SETTLEMENT'
                WHEN jb.bank_variance_paise > jb.amount_tolerance_paise THEN 'OVER_SETTLEMENT'
                WHEN jb.bank_posting_date > jb.settlement_due_date THEN 'MATCHED_LATE'
                ELSE 'MATCHED'
            END AS primary_status,
            (
                SELECT COALESCE(jsonb_agg(flag), '[]'::jsonb)
                FROM (
                    SELECT 'DEPENDS_ON_AMBIGUOUS_PAYMENT' AS flag WHERE jb.has_ambiguous_payments
                    UNION ALL
                    SELECT 'FEE_VARIANCE_IN_BATCH' WHERE jb.has_fee_variance_in_batch
                    UNION ALL
                    SELECT 'DUPLICATE_BANK_ENTRY' WHERE jb.bank_entry_count > 1
                    UNION ALL
                    SELECT 'LATE_DEPOSIT' WHERE jb.has_gw_batch AND jb.bank_entry_count >= 1 AND jb.bank_posting_date > jb.settlement_due_date
                    UNION ALL
                    SELECT 'SHORT_CREDIT' WHERE jb.has_gw_batch AND jb.bank_entry_count = 1 AND jb.bank_variance_paise < -jb.amount_tolerance_paise
                    UNION ALL
                    SELECT 'OVER_CREDIT' WHERE jb.has_gw_batch AND jb.bank_entry_count = 1 AND jb.bank_variance_paise > jb.amount_tolerance_paise
                    UNION ALL
                    SELECT 'WITHIN_SETTLEMENT_WINDOW' WHERE jb.has_gw_batch AND jb.bank_entry_count = 0 AND p_as_of_date <= jb.settlement_due_date
                    UNION ALL
                    SELECT 'PAST_SETTLEMENT_DUE' WHERE jb.has_gw_batch AND jb.bank_entry_count = 0 AND p_as_of_date > jb.settlement_due_date
                    UNION ALL
                    SELECT 'MAPPED_FROM_BANK_REF' WHERE jb.any_mapped_from_bank_ref
                ) flags
            ) AS reason_flags
        FROM joined_batches jb
    )
    INSERT INTO reconciliation_settlement_results (
        run_id, workspace_id, merchant_id, gateway, norm_batch_ref,
        settlement_batch_display, batch_payment_date, settlement_due_date, bank_posting_date,
        payment_count, gw_gross_paise, gw_fee_paise, gw_refund_paise, gw_adjustment_paise,
        expected_bank_credit_paise, actual_bank_deposit_paise, bank_variance_paise,
        bank_entry_count, has_ambiguous_payments, primary_status, reason_flags, bank_entry_ids
    )
    SELECT
        p_run_id, p_workspace_id, merchant_id, gateway, norm_batch_ref,
        settlement_batch_display, batch_payment_date, settlement_due_date, bank_posting_date,
        payment_count, gw_gross_paise, gw_fee_paise, gw_refund_paise, gw_adjustment_paise,
        expected_bank_credit_paise, actual_bank_deposit_paise, bank_variance_paise,
        bank_entry_count, has_ambiguous_payments, primary_status, reason_flags, bank_entry_ids
    FROM classified_batches;

    -- =========================================================================
    -- Generate Exception Queue Entries (triggers audit CREATED event automatically)
    -- =========================================================================
    INSERT INTO exceptions (
        workspace_id, run_id, level, payment_result_id, settlement_result_id,
        merchant_id, gateway, reference_key, exception_code, reason_summary,
        signed_variance_paise, exposure_paise, age_days, recommendation, review_status
    )
    SELECT
        p_workspace_id,
        p_run_id,
        'PAYMENT',
        rpr.id,
        NULL,
        rpr.merchant_id,
        rpr.gateway,
        rpr.payment_reference_display,
        rpr.primary_status,
        CASE rpr.primary_status
            WHEN 'AMOUNT_MISMATCH' THEN 'Gateway gross (' || rpr.gw_gross_paise || 'p) differs from ledger gross (' || rpr.ledger_gross_paise || 'p).'
            WHEN 'REFUND_MISMATCH' THEN 'Gateway refund (' || rpr.gw_refund_paise || 'p) differs from ledger refund (' || rpr.ledger_refund_paise || 'p).'
            WHEN 'FEE_VARIANCE' THEN 'Actual gateway fee (' || rpr.actual_fee_paise || 'p) differs from contracted rule fee (' || rpr.expected_fee_paise || 'p).'
            WHEN 'MISSING_IN_GATEWAY' THEN 'Payment captured on internal ledger is missing in gateway settlement feed.'
            WHEN 'MISSING_IN_LEDGER' THEN 'Gateway settlement record has no matching entry in internal ledger.'
            WHEN 'AMBIGUOUS_DUPLICATE' THEN 'Multiple source records share normalized reference (' || rpr.ledger_count || ' ledger, ' || rpr.gateway_count || ' gateway).'
            ELSE rpr.primary_status
        END,
        CASE rpr.primary_status
            WHEN 'FEE_VARIANCE' THEN rpr.fee_variance_paise
            WHEN 'REFUND_MISMATCH' THEN -rpr.refund_variance_paise
            ELSE rpr.amount_variance_paise
        END,
        CASE rpr.primary_status
            WHEN 'FEE_VARIANCE' THEN ABS(rpr.fee_variance_paise)
            WHEN 'REFUND_MISMATCH' THEN ABS(rpr.refund_variance_paise)
            WHEN 'MISSING_IN_GATEWAY' THEN rpr.ledger_gross_paise
            WHEN 'MISSING_IN_LEDGER' THEN rpr.gw_gross_paise
            ELSE GREATEST(ABS(rpr.amount_variance_paise), 0)
        END,
        GREATEST(0, (p_as_of_date - rpr.payment_date)),
        CASE rpr.primary_status
            WHEN 'FEE_VARIANCE' THEN 'Verify gateway MDR tariff schedule and raise fee dispute credit note.'
            WHEN 'REFUND_MISMATCH' THEN 'Confirm refund ARN with gateway settlement report and update OMS.'
            WHEN 'MISSING_IN_GATEWAY' THEN 'Verify gateway capture status; check if settlement falls in next cutoff window.'
            WHEN 'MISSING_IN_LEDGER' THEN 'Check unrecorded webhook/order capture in OMS before posting manual journal.'
            WHEN 'AMBIGUOUS_DUPLICATE' THEN 'Inspect candidate source IDs; void duplicate ledger row or separate gateway retries.'
            ELSE 'Investigate payment variance with gateway operations.'
        END,
        'OPEN'
    FROM reconciliation_payment_results rpr
    WHERE rpr.run_id = p_run_id
      AND rpr.primary_status <> 'MATCHED';

    INSERT INTO exceptions (
        workspace_id, run_id, level, payment_result_id, settlement_result_id,
        merchant_id, gateway, reference_key, exception_code, reason_summary,
        signed_variance_paise, exposure_paise, age_days, recommendation, review_status
    )
    SELECT
        p_workspace_id,
        p_run_id,
        'SETTLEMENT',
        NULL,
        rsr.id,
        rsr.merchant_id,
        rsr.gateway,
        rsr.settlement_batch_display,
        rsr.primary_status,
        CASE rsr.primary_status
            WHEN 'SHORT_SETTLEMENT' THEN 'Bank deposit (' || rsr.actual_bank_deposit_paise || 'p) is less than expected bank credit (' || rsr.expected_bank_credit_paise || 'p).'
            WHEN 'OVER_SETTLEMENT' THEN 'Bank deposit (' || rsr.actual_bank_deposit_paise || 'p) exceeds expected bank credit (' || rsr.expected_bank_credit_paise || 'p).'
            WHEN 'MISSING_IN_BANK' THEN 'Expected bank credit past settlement due date (' || COALESCE(rsr.settlement_due_date::TEXT, '') || ') with no bank deposit.'
            WHEN 'BANK_ONLY_CREDIT' THEN 'Bank statement deposit has no corresponding gateway settlement batch.'
            WHEN 'DUPLICATE_DEPOSIT' THEN 'Multiple bank entries (' || rsr.bank_entry_count || ') posted against a single settlement batch.'
            WHEN 'AMBIGUOUS_BATCH' THEN 'Settlement batch depends on ambiguous duplicate payment reference(s).'
            ELSE rsr.primary_status
        END,
        rsr.bank_variance_paise,
        CASE rsr.primary_status
            WHEN 'MISSING_IN_BANK' THEN ABS(rsr.expected_bank_credit_paise)
            WHEN 'BANK_ONLY_CREDIT' THEN ABS(rsr.actual_bank_deposit_paise)
            WHEN 'AMBIGUOUS_BATCH' THEN GREATEST(ABS(rsr.bank_variance_paise), ABS(rsr.expected_bank_credit_paise - rsr.actual_bank_deposit_paise))
            ELSE ABS(rsr.bank_variance_paise)
        END,
        GREATEST(0, (p_as_of_date - COALESCE(rsr.settlement_due_date, rsr.bank_posting_date, p_as_of_date))),
        CASE rsr.primary_status
            WHEN 'SHORT_SETTLEMENT' THEN 'Trace gateway batch deductions/holdbacks and claim shortfall with nodal bank/gateway.'
            WHEN 'OVER_SETTLEMENT' THEN 'Hold excess bank credit in suspense ledger pending gateway reversal notice.'
            WHEN 'MISSING_IN_BANK' THEN 'Escalate overdue UTR settlement with acquiring bank treasury desk.'
            WHEN 'BANK_ONLY_CREDIT' THEN 'Request missing gateway settlement detail file for deposited UTR.'
            WHEN 'DUPLICATE_DEPOSIT' THEN 'Confirm duplicate credit with bank statement and prepare clawback entry.'
            WHEN 'AMBIGUOUS_BATCH' THEN 'Resolve underlying ambiguous Level A payment duplicates first, then re-run.'
            ELSE 'Review bank settlement variance.'
        END,
        'OPEN'
    FROM reconciliation_settlement_results rsr
    WHERE rsr.run_id = p_run_id
      AND rsr.primary_status NOT IN ('MATCHED', 'MATCHED_LATE', 'PENDING');

    -- Compute run-level KPI summary metrics (single source of truth matching dashboard & reports)
    SELECT jsonb_build_object(
        'payment_total', COUNT(rpr.*),
        'payment_matched', COUNT(*) FILTER (WHERE rpr.primary_status = 'MATCHED'),
        'payment_exceptions', COUNT(*) FILTER (WHERE rpr.primary_status <> 'MATCHED'),
        'ledger_gross_paise', COALESCE(SUM(rpr.ledger_gross_paise), 0),
        'gw_gross_paise', COALESCE(SUM(rpr.gw_gross_paise), 0),
        'expected_fee_paise', COALESCE(SUM(rpr.expected_fee_paise), 0),
        'actual_fee_paise', COALESCE(SUM(rpr.actual_fee_paise), 0),
        'fee_variance_paise', COALESCE(SUM(rpr.fee_variance_paise) FILTER (WHERE rpr.primary_status = 'FEE_VARIANCE'), 0),
        'payment_exception_exposure_paise', (
            SELECT COALESCE(SUM(e.exposure_paise), 0)
            FROM exceptions e WHERE e.run_id = p_run_id AND e.level = 'PAYMENT'
        )
    ) INTO v_summary
    FROM reconciliation_payment_results rpr
    WHERE rpr.run_id = p_run_id;

    SELECT v_summary || jsonb_build_object(
        'settlement_total', COUNT(rsr.*),
        'settlement_eligible_settled', COUNT(*) FILTER (WHERE rsr.primary_status <> 'PENDING'),
        'settlement_matched', COUNT(*) FILTER (WHERE rsr.primary_status IN ('MATCHED', 'MATCHED_LATE')),
        'settlement_matched_on_time', COUNT(*) FILTER (WHERE rsr.primary_status = 'MATCHED'),
        'settlement_matched_late', COUNT(*) FILTER (WHERE rsr.primary_status = 'MATCHED_LATE'),
        'settlement_pending', COUNT(*) FILTER (WHERE rsr.primary_status = 'PENDING'),
        'settlement_exceptions', COUNT(*) FILTER (WHERE rsr.primary_status NOT IN ('MATCHED', 'MATCHED_LATE', 'PENDING')),
        'expected_bank_credit_paise', COALESCE(SUM(rsr.expected_bank_credit_paise), 0),
        'actual_bank_deposit_paise', COALESCE(SUM(rsr.actual_bank_deposit_paise), 0),
        'bank_signed_variance_paise', COALESCE(SUM(rsr.bank_variance_paise) FILTER (WHERE rsr.primary_status <> 'PENDING'), 0),
        'pending_bank_credit_paise', COALESCE(SUM(rsr.expected_bank_credit_paise) FILTER (WHERE rsr.primary_status = 'PENDING'), 0),
        'settlement_exception_exposure_paise', (
            SELECT COALESCE(SUM(e.exposure_paise), 0)
            FROM exceptions e WHERE e.run_id = p_run_id AND e.level = 'SETTLEMENT'
        ),
        'total_open_exceptions', (
            SELECT COUNT(*) FROM exceptions e WHERE e.run_id = p_run_id AND e.review_status <> 'RESOLVED'
        ),
        'total_exceptions', (
            SELECT COUNT(*) FROM exceptions e WHERE e.run_id = p_run_id
        ),
        'total_exception_exposure_paise', (
            SELECT COALESCE(SUM(e.exposure_paise), 0) FROM exceptions e WHERE e.run_id = p_run_id
        )
    ) INTO v_summary
    FROM reconciliation_settlement_results rsr
    WHERE rsr.run_id = p_run_id;

    v_completed_at := clock_timestamp();
    v_duration_ms := GREATEST(1, EXTRACT(EPOCH FROM (v_completed_at - v_started_at))::INTEGER * 1000
                     + (EXTRACT(MILLISECONDS FROM (v_completed_at - v_started_at))::INTEGER % 1000));

    UPDATE reconciliation_runs
    SET status = 'COMPLETED',
        summary_metrics = v_summary,
        completed_at = v_completed_at,
        duration_ms = v_duration_ms
    WHERE id = p_run_id;
END;
$$;
