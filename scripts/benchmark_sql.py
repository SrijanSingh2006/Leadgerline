"""Reproducible SQL Performance Benchmark (100,000+ rows) on PostgreSQL 16.

Captures BEFORE (unindexed sequential/sort) and AFTER (composite covering index)
EXPLAIN (ANALYZE, BUFFERS) plans, repeated warm runtimes, and strict result equivalence.
"""

import argparse
import os
import statistics
import sys
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.jobs.migrate import run_migrations  # noqa: E402
from app.services.demo_data import generate_benchmark_rows  # noqa: E402
from app.services.import_service import normalize_batch_ref, normalize_ref, parse_ist_date, parse_money_paise  # noqa: E402

MIGRATION_DSN = os.environ.get(
    "MIGRATION_DATABASE_URL",
    "postgresql://ledgerline_migrator:ledgerline_migrator_dev_pw@127.0.0.1:5432/ledgerline_test",
)


BENCHMARK_QUERY = """
WITH ledger_scoped AS (
    SELECT
        pl.merchant_id, pl.gateway, pl.norm_payment_ref, pl.payment_date, pl.payment_channel,
        pl.gross_paise, pl.refund_paise,
        COUNT(*) OVER (PARTITION BY pl.merchant_id, pl.gateway, pl.norm_payment_ref) AS l_cnt
    FROM payments_ledger pl
    WHERE pl.workspace_id = %s
      AND pl.payment_date BETWEEN DATE '2026-10-01' AND DATE '2026-11-15'
),
gw_scoped AS (
    SELECT
        gs.merchant_id, gs.gateway, gs.norm_payment_ref, gs.norm_batch_ref,
        gs.gross_paise, gs.fee_paise, gs.refund_paise,
        COUNT(*) OVER (PARTITION BY gs.merchant_id, gs.gateway, gs.norm_payment_ref) AS g_cnt
    FROM gateway_settlements gs
    WHERE gs.workspace_id = %s
      AND gs.payment_date BETWEEN DATE '2026-10-01' AND DATE '2026-11-15'
)
SELECT
    COALESCE(l.gateway, g.gateway) AS gateway,
    COUNT(*) AS total_keys,
    COUNT(*) FILTER (WHERE l.l_cnt = 1 AND g.g_cnt = 1 AND l.gross_paise = g.gross_paise AND l.refund_paise = g.refund_paise) AS matched_keys,
    COALESCE(SUM(l.gross_paise), 0) AS sum_ledger_gross,
    COALESCE(SUM(g.gross_paise), 0) AS sum_gw_gross,
    COALESCE(SUM(g.fee_paise), 0) AS sum_gw_fee
FROM ledger_scoped l
FULL OUTER JOIN gw_scoped g
  ON l.merchant_id = g.merchant_id
 AND l.gateway = g.gateway
 AND l.norm_payment_ref = g.norm_payment_ref
GROUP BY COALESCE(l.gateway, g.gateway)
ORDER BY gateway;
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Ledgerline 100k SQL Benchmark")
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    run_migrations(MIGRATION_DSN, ROOT_DIR / "migrations")
    data = generate_benchmark_rows(num_payments=args.rows, seed=42)

    with psycopg.connect(MIGRATION_DSN, autocommit=False, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM payments_ledger WHERE workspace_id IN (SELECT id FROM workspaces WHERE name = 'Bench Workspace')")
            cur.execute("DELETE FROM gateway_settlements WHERE workspace_id IN (SELECT id FROM workspaces WHERE name = 'Bench Workspace')")
            cur.execute("DELETE FROM workspaces WHERE name = 'Bench Workspace'")
            cur.execute("DELETE FROM users WHERE email = 'benchmark@example.com'")
            cur.execute(
                """
                INSERT INTO users (email, full_name, password_hash)
                VALUES ('benchmark@example.com', 'Benchmark Runner', '$argon2id$v=19$m=65536,t=3,p=2$bench$bench')
                RETURNING id
                """
            )
            uid = cur.fetchone()["id"]
            cur.execute(
                """
                INSERT INTO workspaces (name, slug, owner_user_id)
                VALUES ('Bench Workspace', 'bench-' || substring(%s::text, 1, 8), %s)
                RETURNING id
                """,
                (uid, uid),
            )
            ws_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO workspace_members (workspace_id, user_id, role) VALUES (%s, %s, 'OWNER')",
                (ws_id, uid),
            )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO import_batches (workspace_id, source_type, filename, file_hash, status, total_rows, accepted_rows, uploaded_by, committed_at)
                VALUES (%s, 'payments_ledger', 'bm_ledger.csv', repeat('a', 64), 'COMMITTED', %s, %s, %s, NOW())
                RETURNING id
                """,
                (ws_id, len(data["payments_ledger"]), len(data["payments_ledger"]), uid),
            )
            imp_l = cur.fetchone()["id"]
            cur.execute(
                """
                INSERT INTO import_batches (workspace_id, source_type, filename, file_hash, status, total_rows, accepted_rows, uploaded_by, committed_at)
                VALUES (%s, 'gateway_settlements', 'bm_gw.csv', repeat('b', 64), 'COMMITTED', %s, %s, %s, NOW())
                RETURNING id
                """,
                (ws_id, len(data["gateway_settlements"]), len(data["gateway_settlements"]), uid),
            )
            imp_g = cur.fetchone()["id"]

            # Fast COPY bulk load
            with cur.copy(
                """
                COPY payments_ledger (
                    workspace_id, import_batch_id, source_entry_id, merchant_id, gateway,
                    payment_reference, norm_payment_ref, payment_date, payment_channel,
                    gross_paise, refund_paise, currency, row_fingerprint
                ) FROM STDIN
                """
            ) as copy:
                for r in data["payments_ledger"]:
                    copy.write_row((
                        ws_id, imp_l, r[0], r[1], r[2], r[3], normalize_ref(r[3]),
                        parse_ist_date(r[4], "d"), r[5],
                        parse_money_paise(r[6], "g"), parse_money_paise(r[7], "r"), "INR", "0" * 64,
                    ))

            with cur.copy(
                """
                COPY gateway_settlements (
                    workspace_id, import_batch_id, source_entry_id, merchant_id, gateway,
                    payment_reference, norm_payment_ref, payment_date, settlement_batch_id, norm_batch_ref,
                    gross_paise, fee_paise, refund_paise, adjustment_paise, currency, row_fingerprint
                ) FROM STDIN
                """
            ) as copy:
                for r in data["gateway_settlements"]:
                    nb, _ = normalize_batch_ref(r[5], "")
                    copy.write_row((
                        ws_id, imp_g, r[0], r[1], r[2], r[3], normalize_ref(r[3]),
                        parse_ist_date(r[4], "d"), r[5], nb,
                        parse_money_paise(r[6], "g"), parse_money_paise(r[7], "f"),
                        parse_money_paise(r[8], "r"), parse_money_paise(r[9], "a", allow_negative=True),
                        "INR", "0" * 64,
                    ))
        conn.commit()

        with conn.cursor() as cur:
            cur.execute("DROP INDEX IF EXISTS idx_ledger_ws_key_date; DROP INDEX IF EXISTS idx_gw_ws_key_date;")
        conn.commit()
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("VACUUM ANALYZE payments_ledger;")
            cur.execute("VACUUM ANALYZE gateway_settlements;")
        conn.autocommit = False

        before_times = []
        before_plan = []
        before_res = None
        with conn.cursor() as cur:
            cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + BENCHMARK_QUERY, (ws_id, ws_id))
            before_plan = [list(row.values())[0] for row in cur.fetchall()]
            for _ in range(args.runs):
                t0 = time.perf_counter()
                cur.execute(BENCHMARK_QUERY, (ws_id, ws_id))
                before_res = cur.fetchall()
                before_times.append((time.perf_counter() - t0) * 1000)
        conn.commit()

        # AFTER: Recreate composite covering indexes with INCLUDE and update visibility map
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE INDEX idx_ledger_ws_key_date
                    ON payments_ledger (workspace_id, merchant_id, gateway, norm_payment_ref, payment_date)
                    INCLUDE (gross_paise, refund_paise, payment_channel, import_batch_id);
                CREATE INDEX idx_gw_ws_key_date
                    ON gateway_settlements (workspace_id, merchant_id, gateway, norm_payment_ref, payment_date)
                    INCLUDE (gross_paise, fee_paise, refund_paise, adjustment_paise, norm_batch_ref, import_batch_id);
                """
            )
        conn.commit()
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("VACUUM ANALYZE payments_ledger;")
            cur.execute("VACUUM ANALYZE gateway_settlements;")
        conn.autocommit = False

        after_times = []
        after_plan = []
        after_res = None
        with conn.cursor() as cur:
            cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + BENCHMARK_QUERY, (ws_id, ws_id))
            after_plan = [list(row.values())[0] for row in cur.fetchall()]
            for _ in range(args.runs):
                t0 = time.perf_counter()
                cur.execute(BENCHMARK_QUERY, (ws_id, ws_id))
                after_res = cur.fetchall()
                after_times.append((time.perf_counter() - t0) * 1000)

        assert before_res == after_res, "Result equivalence check failed!"

        # Clean up synthetic benchmark user from test DB
        with conn.cursor() as cur:
            cur.execute("DELETE FROM payments_ledger WHERE workspace_id = %s", (ws_id,))
            cur.execute("DELETE FROM gateway_settlements WHERE workspace_id = %s", (ws_id,))
            cur.execute("DELETE FROM workspaces WHERE id = %s", (ws_id,))
            cur.execute("DELETE FROM users WHERE id = %s", (uid,))
        conn.commit()

    print(f"Dataset size: ledger={len(data['payments_ledger'])}, gateway={len(data['gateway_settlements'])}")
    print(f"Equivalence check: PASSED (rows={len(after_res)})")
    print(f"BEFORE median_ms={statistics.median(before_times):.2f}, runs={[round(x, 2) for x in before_times]}")
    print(f"AFTER  median_ms={statistics.median(after_times):.2f}, runs={[round(x, 2) for x in after_times]}")
    print("\n--- BEFORE EXPLAIN (ANALYZE, BUFFERS) ---")
    print("\n".join(before_plan))
    print("\n--- AFTER EXPLAIN (ANALYZE, BUFFERS) ---")
    print("\n".join(after_plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
