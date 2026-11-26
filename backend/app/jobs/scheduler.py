"""Long-running scheduler daemon for periodic reconciliation runs."""

import logging
import signal
import sys
import time
from pathlib import Path

_BACKEND_DIR = str(Path(__file__).resolve().parents[2])
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config import get_settings
from app.db import close_pool, init_pool
from app.jobs.reconcile_job import run_all_eligible_workspaces

logger = logging.getLogger(__name__)
_running = True


def _handle_sig(*_args) -> None:
    global _running
    _running = False


def main() -> int:
    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    settings = get_settings()
    interval = max(60, settings.scheduler_interval_seconds)
    init_pool()
    try:
        if settings.scheduler_run_on_startup:
            run_all_eligible_workspaces()

        while _running:
            time.sleep(1)
            elapsed = getattr(main, "_elapsed", 0) + 1
            if elapsed >= interval:
                elapsed = 0
                try:
                    run_all_eligible_workspaces()
                except Exception as exc:
                    logger.error("Scheduler cycle error: %s", exc)
            main._elapsed = elapsed
    finally:
        close_pool()
    return 0


if __name__ == "__main__":
    sys.exit(main())
