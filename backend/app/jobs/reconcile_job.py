"""CLI scheduled/manual reconciliation job reusing application services and run_reconciliation."""

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from uuid import UUID
from zoneinfo import ZoneInfo

_BACKEND_DIR = str(Path(__file__).resolve().parents[2])
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.db import close_pool, get_db_conn, init_pool
from app.services.recon_service import execute_reconciliation_run

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def run_for_workspace(
    workspace_id: UUID,
    as_of_date: Optional[date] = None,
    cutoff_ts: Optional[datetime] = None,
    run_mode: str = "SCHEDULED",
) -> dict:
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT w.owner_user_id, u.email
                FROM workspaces w
                JOIN users u ON u.id = w.owner_user_id
                WHERE w.id = %s
                """,
                (workspace_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise RuntimeError(f"Workspace {workspace_id} not found.")
    return execute_reconciliation_run(
        workspace_id=workspace_id,
        triggered_by=row["owner_user_id"],
        actor_email=row["email"],
        as_of_date=as_of_date,
        cutoff_ts=cutoff_ts,
        run_mode=run_mode,
    )


def run_all_eligible_workspaces(as_of_date: Optional[date] = None) -> int:
    """Run scheduled reconciliation for every workspace that has all three feeds committed."""
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT w.id AS workspace_id
                FROM workspaces w
                WHERE EXISTS (SELECT 1 FROM payments_ledger pl WHERE pl.workspace_id = w.id)
                  AND EXISTS (SELECT 1 FROM gateway_settlements gs WHERE gs.workspace_id = w.id)
                  AND EXISTS (SELECT 1 FROM bank_statements bs WHERE bs.workspace_id = w.id)
                """
            )
            ws_ids = [r["workspace_id"] for r in cur.fetchall()]

    success_count = 0
    for ws_id in ws_ids:
        try:
            res = run_for_workspace(ws_id, as_of_date=as_of_date, run_mode="SCHEDULED")
            logger.info("Scheduled run %s completed for workspace %s", res["id"], ws_id)
            success_count += 1
        except Exception as exc:
            logger.error("Scheduled run failed for workspace %s: %s", ws_id, exc)
    return success_count


def main() -> int:
    parser = argparse.ArgumentParser(description="Ledgerline CLI reconciliation job")
    parser.add_argument("--workspace-id", type=str, default=None, help="Optional workspace UUID")
    parser.add_argument("--as-of-date", type=str, default=None, help="Optional YYYY-MM-DD (Asia/Kolkata)")
    parser.add_argument("--mode", type=str, default="SCHEDULED", choices=["SCHEDULED", "MANUAL"])
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_pool()
    try:
        parsed_date = date.fromisoformat(args.as_of_date) if args.as_of_date else None
        if args.workspace_id:
            res = run_for_workspace(UUID(args.workspace_id), as_of_date=parsed_date, run_mode=args.mode)
            print(f"Completed {args.mode} run {res['id']} status={res['status']}")
        else:
            count = run_all_eligible_workspaces(as_of_date=parsed_date)
            print(f"Scheduled job processed {count} eligible workspace(s).")
        return 0
    finally:
        close_pool()


if __name__ == "__main__":
    sys.exit(main())
