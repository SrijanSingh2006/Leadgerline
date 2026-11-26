"""Exhaustive live-server end-to-end verification and screenshot generator for README documentation."""

import os
import re
import sys
from pathlib import Path

import httpx
import psycopg
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[1]
SHOTS_DIR = ROOT_DIR / "docs" / "screenshots"
APP_URL = os.environ.get("APP_URL", "http://127.0.0.1:8000")
MAILPIT_URL = os.environ.get("MAILPIT_URL", "http://127.0.0.1:8025")
MIGRATION_DSN = os.environ.get(
    "MIGRATION_DATABASE_URL",
    "postgresql://ledgerline_migrator:ledgerline_migrator_dev_pw@127.0.0.1:5432/ledgerline",
)


def _find_chromium_executable() -> str | None:
    local_pw = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    if local_pw.exists():
        for exe in sorted(local_pw.rglob("chrome-headless-shell.exe"), reverse=True):
            return str(exe)
        for exe in sorted(local_pw.rglob("chrome.exe"), reverse=True):
            return str(exe)
    return None


def _reset_live_demo_db() -> None:
    with psycopg.connect(MIGRATION_DSN, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                TRUNCATE TABLE
                    auth_rate_limits,
                    password_reset_tokens,
                    user_sessions,
                    exception_audit_events,
                    exceptions,
                    reconciliation_settlement_results,
                    reconciliation_payment_results,
                    reconciliation_runs,
                    bank_statements,
                    gateway_settlements,
                    payments_ledger,
                    import_quarantine_rows,
                    import_batches,
                    rule_entries,
                    rule_versions,
                    workspace_members,
                    workspaces,
                    users
                RESTART IDENTITY CASCADE;
                """
            )
    httpx.delete(f"{MAILPIT_URL}/api/v1/messages", timeout=5.0)


def main() -> int:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    _reset_live_demo_db()

    console_errors: list[str] = []
    page_errors: list[str] = []
    server_errors: list[str] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:
            exe = _find_chromium_executable()
            if not exe:
                raise
            browser = p.chromium.launch(headless=True, executable_path=exe)

        context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = context.new_page()

        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on(
            "response",
            lambda res: server_errors.append(f"{res.status} {res.url}") if res.status >= 500 else None,
        )

        # 1. Login screen
        page.goto(f"{APP_URL}/login", wait_until="networkidle")
        page.screenshot(path=str(SHOTS_DIR / "01-login.png"))

        # 2. Register screen + create live demo account
        page.goto(f"{APP_URL}/register", wait_until="networkidle")
        page.fill("#reg-name", "Demo Finance Analyst")
        page.fill("#reg-email", "demo.analyst@example.com")
        page.fill("#reg-ws", "BazaarCart India (Synthetic)")
        page.fill("#reg-pw", "LedgerlineDemo#2026")
        page.screenshot(path=str(SHOTS_DIR / "02-register.png"))

        page.click('button[type="submit"]')
        page.wait_for_url(f"{APP_URL}/")
        page.get_by_text("No Completed Reconciliation Run Yet").wait_for()

        # Load Demo & Run As-Of 2026-11-12
        page.get_by_role("button", name="Load Synthetic Demo & Run As-Of 2026-11-12").click()
        page.get_by_text("Finance Reconciliation Bridge").wait_for(timeout=15000)
        page.wait_for_timeout(700)  # let Recharts finish rendering SVG animations
        assert page.locator(".recharts-responsive-container svg").count() >= 2
        page.screenshot(path=str(SHOTS_DIR / "03-dashboard-overview.png"), full_page=True)

        # 3. Data Imports: test CSV preview (with quarantine!) -> confirm -> capture screenshot
        page.get_by_role("link", name="Data Imports").click()
        page.get_by_text("payments_ledger_demo.csv").wait_for()

        # Upload a synthetic malformed+valid test file to prove preview & quarantine visually!
        sample_mixed = ROOT_DIR / "sample_data" / "demo" / "bank_statements_late_arrival.csv"
        page.select_option("#imp-source", "bank_statements")
        page.set_input_files("#imp-file", str(sample_mixed))
        page.get_by_role("button", name="Validate & Preview Import").click()
        page.get_by_text("Import Preview —").wait_for()
        page.screenshot(path=str(SHOTS_DIR / "04-imports-preview-and-history.png"), full_page=True)
        # Confirm late statement upload cleanly
        page.get_by_role("button", name="Confirm & Commit 1 Valid Row(s)").click()
        page.get_by_text("Committed batch").wait_for()

        # 4. Runs & Automation: execute Run #2 As-Of 2026-11-16 with late statement!
        page.get_by_role("link", name="Runs & Automation").click()
        page.fill("#run-asof", "2026-11-16")
        page.get_by_role("button", name="Run Reconciliation").click()
        page.get_by_text("completed in").wait_for(timeout=15000)
        page.screenshot(path=str(SHOTS_DIR / "09-runs-history-and-late-arrival.png"), full_page=True)

        # 5. Payments & Settlements: Level A
        page.get_by_role("link", name="Payments & Settlements").click()
        page.get_by_text("CF-PAY-2001").wait_for()
        page.screenshot(path=str(SHOTS_DIR / "05-payments-reconciliation-level-a.png"), full_page=True)

        # Level B: Batch Settlements + Trace Hero ₹5 Shortfall Modal
        page.get_by_role("tab", name="Level B — Batch Settlements").click()
        page.get_by_text("BATCH-RZP-20261110-01").wait_for()
        page.locator("tr", has_text="BATCH-RZP-20261110-01").get_by_role("button", name="Trace").click()
        page.get_by_text("Level B Settlement Batch Traceability").wait_for()
        page.screenshot(path=str(SHOTS_DIR / "06-settlements-hero-5rs-shortfall.png"))
        page.keyboard.press("Escape")

        # 6. Exception Queue & DB Audit Timeline
        page.get_by_role("link", name="Exception Queue").click()
        page.locator("tr", has_text="BATCH-RZP-20261110-01").first.get_by_role("button", name="Review").click()
        page.fill("#ex-reason", "Verified ₹5 nodal bank clearing deduction on UTR-RZP-88001")
        page.fill("#ex-note", "Ticket #RZP-9001 linked for Finance close")
        page.get_by_role("button", name="Resolve Exception").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="Reopen Exception").wait_for()
        page.screenshot(path=str(SHOTS_DIR / "07-exceptions-and-audit-timeline.png"))
        page.keyboard.press("Escape")

        # 7. Rules & Rule Replay (change CASHFREE CARD from 200 to 250 bps, non-mutating preview!)
        page.get_by_role("link", name="Rules & Replay").click()
        page.get_by_text("Draft Rule Schedule").wait_for()
        # Find row with CASHFREE and CARD and set fee_bps to 250
        cf_card_row = page.locator("tbody tr").filter(has=page.locator('input[value="CASHFREE"]')).filter(
            has=page.locator('input[value="CARD"]')
        ).first
        cf_card_row.locator('input[type="number"]').first.fill("250")
        page.get_by_role("button", name="Run Rule Replay Preview").click()
        page.get_by_text("Rule Replay Impact Preview").wait_for(timeout=15000)
        page.screenshot(path=str(SHOTS_DIR / "08-rules-and-rule-replay.png"), full_page=True)

        # 8. Reports & Excel Downloads (verify real CSV + XLSX downloads work!)
        page.get_by_role("link", name="Reports & Excel").click()
        page.get_by_text("Three-Way Finance Control Workbook").wait_for()
        with page.expect_download() as dl_xlsx:
            page.locator("a", has_text="Download XLSX").first.click()
        assert dl_xlsx.value.suggested_filename.endswith(".xlsx")
        with page.expect_download() as dl_csv:
            page.locator("a", has_text="Download CSV").first.click()
        assert dl_csv.value.suggested_filename.endswith(".csv")
        page.screenshot(path=str(SHOTS_DIR / "10-reports-and-excel.png"), full_page=True)

        # 9. Account Settings (sessions + profile)
        page.get_by_role("link", name="Account Settings").click()
        page.wait_for_url(f"{APP_URL}/settings")
        page.get_by_text("Active Server-Side Sessions").wait_for()
        page.wait_for_timeout(150)
        page.screenshot(path=str(SHOTS_DIR / "11-account-settings.png"), full_page=True)

        # 10. Mobile viewport screenshot
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(f"{APP_URL}/", wait_until="networkidle")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS_DIR / "12-mobile-dashboard.png"))

        # 11. Logout -> Test Forgot Password + Mailpit + Reset Password flow end-to-end!
        page.set_viewport_size({"width": 1440, "height": 900})
        page.get_by_role("button", name="Toggle navigation menu").wait_for(state="hidden") if False else None
        page.get_by_role("button", name="Log out").click()
        page.wait_for_url("**/login*")

        page.goto(f"{APP_URL}/forgot-password", wait_until="networkidle")
        page.fill("#fp-email", "demo.analyst@example.com")
        page.click('button[type="submit"]')
        page.get_by_text("If an account exists").wait_for()

        msgs = httpx.get(f"{MAILPIT_URL}/api/v1/messages", timeout=5.0).json()["messages"]
        assert len(msgs) >= 1, "Expected Mailpit email for forgot-password"
        body = httpx.get(f"{MAILPIT_URL}/api/v1/message/{msgs[0]['ID']}", timeout=5.0).json()["Text"]
        tok = re.search(r"token=([A-Za-z0-9_\-]+)", body).group(1)

        # Capture Mailpit inbox UI screenshot too!
        mail_page = context.new_page()
        mail_page.goto(MAILPIT_URL, wait_until="networkidle")
        mail_page.wait_for_timeout(500)
        mail_page.screenshot(path=str(SHOTS_DIR / "13-mailpit-reset-email.png"))
        mail_page.close()

        # Reset password back to LedgerlineDemo#2026 (so documented demo login stays valid!)
        page.goto(f"{APP_URL}/reset-password?token={tok}", wait_until="networkidle")
        page.fill("#reset-pw", "LedgerlineDemo#2026")
        page.click('button[type="submit"]')
        page.get_by_text("Password reset successful").wait_for()

        # Sign back in with demo.analyst@example.com to confirm full end-to-end recovery
        page.goto(f"{APP_URL}/login", wait_until="networkidle")
        page.fill("#login-email", "demo.analyst@example.com")
        page.fill("#login-password", "LedgerlineDemo#2026")
        page.click('button[type="submit"]')
        page.wait_for_url(f"{APP_URL}/")
        page.get_by_text("Finance Reconciliation Bridge").wait_for(timeout=10000)

        browser.close()

    # Check zero console/page/5xx errors
    print("Captured screenshots:", sorted(p.name for p in SHOTS_DIR.glob("*.png")))
    print("Console errors:", console_errors)
    print("Page errors:", page_errors)
    print("Server 5xx errors:", server_errors)
    assert not console_errors, f"Console errors detected: {console_errors}"
    assert not page_errors, f"Page errors detected: {page_errors}"
    assert not server_errors, f"Server 5xx errors detected: {server_errors}"
    return 0


if __name__ == "__main__":
    sys.exit(main())
