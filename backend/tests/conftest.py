"""Shared pytest fixtures for PostgreSQL 16 integration, security, and reconciliation tests."""

import os
import sys
from pathlib import Path
from typing import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql://ledgerline_migrator:ledgerline_migrator_dev_pw@127.0.0.1:5432/ledgerline_test",
)
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://ledgerline_app:ledgerline_app_dev_pw@127.0.0.1:5432/ledgerline_test",
)
os.environ.setdefault("SMTP_HOST", "127.0.0.1")
os.environ.setdefault("SMTP_PORT", "1025")
os.environ.setdefault("APP_BASE_URL", "http://localhost:8000")
os.environ.setdefault("CORS_ALLOWED_ORIGINS", "http://localhost:8000,http://testserver")

from app.config import get_settings  # noqa: E402
from app.jobs.migrate import run_migrations  # noqa: E402
from app.main import create_app  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def ensure_test_migrations() -> None:
    run_migrations(os.environ["MIGRATION_DATABASE_URL"], ROOT_DIR / "migrations")


def clean_database() -> None:
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"], autocommit=True) as conn:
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


@pytest.fixture()
def client() -> Iterator[TestClient]:
    clean_database()
    app = create_app()
    with TestClient(app) as c:
        yield c


def register_and_get_csrf(
    client: TestClient,
    email: str,
    password: str = "Ledgerline@2026!",
    full_name: str = "Test Analyst",
    workspace_name: str = "Test Workspace",
) -> dict:
    resp = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "full_name": full_name,
            "password": password,
            "workspace_name": workspace_name,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()
