"""Authentication lifecycle, Mailpit password reset, CSRF, RBAC/workspace isolation, and DB privilege tests."""

import os
import re
from datetime import datetime, timedelta, timezone

import httpx
import psycopg
from fastapi.testclient import TestClient

from tests.conftest import register_and_get_csrf


def test_runtime_role_cannot_execute_ddl() -> None:
    """Least-privilege runtime DB role (ledgerline_app) must be blocked from DDL operations."""
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            try:
                cur.execute("CREATE TABLE illegal_table (id INT)")
                assert False, "Runtime role should not have CREATE TABLE privilege"
            except psycopg.errors.InsufficientPrivilege:
                conn.rollback()


def test_anonymous_access_and_security_headers(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"
    assert "default-src 'self'" in health.headers.get("content-security-policy", "")

    assert client.get("/api/recon/dashboard").status_code == 401
    assert client.get("/api/imports").status_code == 401
    assert client.get("/api/reports/download?run_id=00000000-0000-0000-0000-000000000000&report_type=finance_summary").status_code == 401


def test_register_argon2_login_csrf_origin_logout_and_rate_limit(client: TestClient) -> None:
    user = register_and_get_csrf(client, "alice@example.com", "StrongPass123!")
    csrf = user["csrf_token"]

    # Verify Argon2id password hash stored in PostgreSQL
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE email = %s", ("alice@example.com",))
            pw_hash = cur.fetchone()[0]
            assert pw_hash.startswith("$argon2id$")

    # Missing CSRF rejected on state-changing request
    no_csrf = client.post("/api/imports/load-demo")
    assert no_csrf.status_code == 403

    # Cross-origin rejected
    bad_origin = client.post(
        "/api/imports/load-demo",
        headers={"X-CSRF-Token": csrf, "Origin": "https://attacker.example"},
    )
    assert bad_origin.status_code == 403

    # Valid CSRF succeeds
    ok = client.post("/api/imports/load-demo", headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 200

    # Logout revokes session
    out = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401

    # Invalid login rejected & rate limit triggers 429 after max attempts
    for _ in range(8):
        r = client.post("/api/auth/login", json={"email": "alice@example.com", "password": "WrongPassword99"})
        assert r.status_code == 401

    rate_limited = client.post("/api/auth/login", json={"email": "alice@example.com", "password": "WrongPassword99"})
    assert rate_limited.status_code == 429
    assert "Retry-After" in rate_limited.headers


def test_mailpit_password_reset_single_use_and_expiry(client: TestClient) -> None:
    register_and_get_csrf(client, "resetuser@example.com", "InitialPass123!")

    # Clear Mailpit inbox before test if Mailpit is running
    mailpit_api = os.environ.get("MAILPIT_API_URL", "http://127.0.0.1:8025")
    httpx.delete(f"{mailpit_api}/api/v1/messages", timeout=5.0)

    # Generic response even for nonexistent email
    ghost = client.post("/api/auth/forgot-password", json={"email": "nonexistent@example.com"})
    assert ghost.status_code == 200

    # Real user reset email delivered to Mailpit
    forgot = client.post("/api/auth/forgot-password", json={"email": "resetuser@example.com"})
    assert forgot.status_code == 200

    msgs = httpx.get(f"{mailpit_api}/api/v1/messages", timeout=5.0).json()["messages"]
    assert len(msgs) >= 1
    latest_id = msgs[0]["ID"]
    body = httpx.get(f"{mailpit_api}/api/v1/message/{latest_id}", timeout=5.0).json()["Text"]
    m = re.search(r"token=([A-Za-z0-9_\-]+)", body)
    assert m is not None, f"Reset token not found in Mailpit body: {body}"
    raw_token = m.group(1)

    # Reset password succeeds
    reset_ok = client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "NewStrongPass456!"},
    )
    assert reset_ok.status_code == 200

    # Reusing the same token must fail
    reused = client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "AnotherPass789!"},
    )
    assert reused.status_code == 400

    # Prior session must be revoked; new password works
    assert client.get("/api/auth/me").status_code == 401
    login_new = client.post(
        "/api/auth/login",
        json={"email": "resetuser@example.com", "password": "NewStrongPass456!"},
    )
    assert login_new.status_code == 200

    # Expired token test
    client.post("/api/auth/forgot-password", json={"email": "resetuser@example.com"})
    msgs2 = httpx.get(f"{mailpit_api}/api/v1/messages", timeout=5.0).json()["messages"]
    body2 = httpx.get(f"{mailpit_api}/api/v1/message/{msgs2[0]['ID']}", timeout=5.0).json()["Text"]
    tok2 = re.search(r"token=([A-Za-z0-9_\-]+)", body2).group(1)
    with psycopg.connect(os.environ["MIGRATION_DATABASE_URL"], autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE password_reset_tokens SET expires_at = %s",
                (datetime.now(timezone.utc) - timedelta(minutes=5),),
            )
    expired = client.post(
        "/api/auth/reset-password",
        json={"token": tok2, "new_password": "AnotherPass999!"},
    )
    assert expired.status_code == 400


def test_cross_workspace_isolation(client: TestClient) -> None:
    app = client.app
    with TestClient(app) as client_a, TestClient(app) as client_b:
        user_a = register_and_get_csrf(client_a, "owner_a@example.com", workspace_name="Workspace A")
        csrf_a = user_a["csrf_token"]
        assert client_a.post("/api/imports/load-demo", headers={"X-CSRF-Token": csrf_a}).status_code == 200
        run_a = client_a.post(
            "/api/runs",
            json={"as_of_date": "2026-11-12"},
            headers={"X-CSRF-Token": csrf_a},
        ).json()
        run_id_a = run_a["id"]
        ex_list_a = client_a.get(f"/api/exceptions?run_id={run_id_a}").json()["items"]
        ex_id_a = ex_list_a[0]["id"]
        pay_id_a = client_a.get(f"/api/recon/payments?run_id={run_id_a}").json()["items"][0]["id"]
        stl_id_a = client_a.get(f"/api/recon/settlements?run_id={run_id_a}").json()["items"][0]["id"]
        imp_id_a = client_a.get("/api/imports").json()[0]["id"]

        user_b = register_and_get_csrf(client_b, "owner_b@example.com", workspace_name="Workspace B")
        csrf_b = user_b["csrf_token"]

        assert client_b.get(f"/api/runs/{run_id_a}").status_code == 404
        assert client_b.get(f"/api/recon/dashboard?run_id={run_id_a}").status_code == 404
        assert client_b.get(f"/api/recon/payments?run_id={run_id_a}").status_code == 404
        assert client_b.get(f"/api/recon/payments/{pay_id_a}").status_code == 404
        assert client_b.get(f"/api/recon/settlements/{stl_id_a}").status_code == 404
        assert client_b.get(f"/api/exceptions/{ex_id_a}").status_code == 404
        assert (
            client_b.patch(
                f"/api/exceptions/{ex_id_a}/review",
                json={"review_status": "RESOLVED", "reason": "Unauthorized attempt"},
                headers={"X-CSRF-Token": csrf_b},
            ).status_code
            == 404
        )
        assert client_b.get(f"/api/imports/{imp_id_a}/quarantine").status_code == 200  # empty or scoped
        assert client_b.get(f"/api/imports/{imp_id_a}/quarantine").json() == []
        assert (
            client_b.get(
                f"/api/reports/download?run_id={run_id_a}&report_type=finance_summary&fmt=csv"
            ).status_code
            == 404
        )
