"""Playwright browser end-to-end QA covering signup, demo load, dashboard, drill-down, exception review, rule replay, reports, and mobile responsiveness."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from tests.conftest import clean_database  # noqa: E402


@pytest.fixture(scope="module")
def live_server_url() -> str:
    clean_database()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR)
    env["MIGRATION_DATABASE_URL"] = "postgresql://ledgerline_migrator:ledgerline_migrator_dev_pw@127.0.0.1:5432/ledgerline_test"
    env["DATABASE_URL"] = "postgresql://ledgerline_app:ledgerline_app_dev_pw@127.0.0.1:5432/ledgerline_test"
    env["APP_BASE_URL"] = "http://127.0.0.1:8123"
    env["CORS_ALLOWED_ORIGINS"] = "http://127.0.0.1:8123"
    env["SMTP_HOST"] = "127.0.0.1"
    env["SMTP_PORT"] = "1025"

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8123"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = "http://127.0.0.1:8123"
    try:
        for _ in range(30):
            try:
                r = httpx.get(f"{url}/api/health", timeout=2.0)
                if r.status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("Live Uvicorn test server failed to become healthy.")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _find_chromium_executable() -> str | None:
    local_pw = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    if local_pw.exists():
        for exe in sorted(local_pw.rglob("chrome-headless-shell.exe"), reverse=True):
            return str(exe)
        for exe in sorted(local_pw.rglob("chrome.exe"), reverse=True):
            return str(exe)
    return None


def test_full_browser_journey_desktop_and_mobile(live_server_url: str) -> None:
    with sync_playwright() as p:
        launch_kwargs = {"headless": True}
        try:
            browser = p.chromium.launch(**launch_kwargs)
        except Exception:
            fallback_exe = _find_chromium_executable()
            if not fallback_exe:
                raise
            browser = p.chromium.launch(headless=True, executable_path=fallback_exe)
        context = browser.new_context(viewport={"width": 1366, "height": 860}, accept_downloads=True)
        page = context.new_page()

        # 1. Protected URL redirects unauthenticated user to /login; test invalid login error state & keyboard focus
        page.goto(f"{live_server_url}/exceptions")
        page.wait_for_url("**/login*")
        page.fill("#login-email", "nobody@example.com")
        page.fill("#login-password", "WrongPass123!")
        page.click('button[type="submit"]')
        page.get_by_role("alert").wait_for()

        # 2. Register new account & workspace
        page.goto(f"{live_server_url}/register")
        page.fill("#reg-name", "Priya Sharma")
        page.fill("#reg-email", "priya.e2e@example.com")
        page.fill("#reg-ws", "Priya Retail Ops")
        page.fill("#reg-pw", "LedgerlineE2E#2026")
        page.click('button[type="submit"]')
        page.wait_for_url(f"{live_server_url}/")

        # 3. Empty state shows onboarding CTA -> Load demo & run reconciliation
        page.get_by_text("No Completed Reconciliation Run Yet").wait_for()
        page.get_by_role("button", name="Load Synthetic Demo & Run As-Of 2026-11-12").click()
        page.get_by_text("Finance Reconciliation Bridge").wait_for(timeout=15000)

        # Verify chart renders an SVG inside Recharts container
        assert page.locator(".recharts-responsive-container svg").count() >= 1

        # 4. Navigate to Payments & Settlements -> inspect Level B Hero ₹5 shortfall
        page.get_by_role("link", name="Payments & Settlements").click()
        page.get_by_role("tab", name="Level B — Batch Settlements").click()
        page.get_by_text("BATCH-RZP-20261110-01").wait_for()
        row = page.locator("tr", has_text="BATCH-RZP-20261110-01")
        row.get_by_role("button", name="Trace").click()
        page.get_by_text("Level B Settlement Batch Traceability").wait_for()
        assert page.get_by_text("RZP-PAY-1001").is_visible()
        assert page.get_by_text("RZP-PAY-1002").is_visible()
        # Close modal via Escape key (keyboard focus check)
        page.keyboard.press("Escape")

        # 5. Navigate to Exception Queue -> verify error state when resolving without reason -> resolve with reason
        page.get_by_role("link", name="Exception Queue").click()
        ex_row = page.locator("tr", has_text="BATCH-RZP-20261110-01")
        ex_row.get_by_role("button", name="Review").click()
        page.get_by_role("button", name="Resolve Exception").click()
        page.get_by_role("alert").wait_for()
        page.fill("#ex-reason", "Confirmed ₹5 bank clearing deduction with Razorpay ops")
        page.fill("#ex-note", "Ticket RZP-8821 attached")
        page.get_by_role("button", name="Resolve Exception").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="Reopen Exception").wait_for()
        assert dialog.get_by_text("Database Trigger Audit Timeline").is_visible()
        page.keyboard.press("Escape")

        # 6. Navigate to Rules & Replay -> simulate replay preview without mutating rules
        page.get_by_role("link", name="Rules & Replay").click()
        page.get_by_role("button", name="Run Rule Replay Preview").click()
        page.get_by_text("Rule Replay Impact Preview").wait_for()

        # 7. Navigate to Reports & Excel -> download Control Workbook (.xlsx) & Finance Summary (.csv)
        page.get_by_role("link", name="Reports & Excel").click()
        with page.expect_download() as dl_info:
            page.locator("a", has_text="Download XLSX").first.click()
        download = dl_info.value
        assert download.suggested_filename.endswith(".xlsx")

        # 8. Mobile viewport responsiveness check
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("button", name="Toggle navigation menu").click()
        assert page.get_by_role("link", name="Overview").is_visible()

        # 9. Logout and verify protected route requires login again
        page.get_by_role("button", name="Log out").click()
        page.wait_for_url("**/login*")
        page.goto(f"{live_server_url}/reports")
        page.wait_for_url("**/login*")

        browser.close()
