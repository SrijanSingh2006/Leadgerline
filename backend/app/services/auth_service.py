"""Authentication, workspace provisioning, session management, and password reset service."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

import psycopg
from fastapi import HTTPException, status

from app.config import get_settings
from app.email_service import send_password_reset_email
from app.security import (
    check_and_increment_rate_limit,
    derive_session_csrf_token,
    digest_token,
    generate_random_token,
    hash_password,
    reset_rate_limit,
    validate_password_strength,
    verify_password,
)


def _slugify(text: str) -> str:
    cleaned = "".join(c.lower() if c.isalnum() else "-" for c in text.strip())
    collapsed = "-".join(part for part in cleaned.split("-") if part)
    return (collapsed or "workspace")[:48]


def _seed_default_rules(cur: psycopg.Cursor, workspace_id: UUID, user_id: UUID) -> UUID:
    """Create default v1 reconciliation rule set for a newly registered workspace."""
    cur.execute(
        """
        INSERT INTO rule_versions (workspace_id, version_number, name, description, is_active, created_by)
        VALUES (
            %s, 1, 'Standard Retail MDR v1 (200 bps)',
            %s,
            TRUE, %s
        )
        RETURNING id
        """,
        (
            workspace_id,
            "Default 2.00% MDR across UPI and Card channels, T+2 business-day settlement window, ₹1.00 fee tolerance.",
            user_id,
        ),
    )
    rv_id = cur.fetchone()["id"]
    # Explicit rule entries demonstrating precedence:
    # 1. Workspace default (*, *, *) -> 200 bps, T+2, ₹0 amount tol, ₹1.00 (100p) fee tol
    # 2. Razorpay UPI -> 200 bps, T+2
    # 3. Cashfree CARD -> 200 bps, T+2
    # 4. PayU CARD -> 200 bps, T+2
    default_entries = [
        ("*", "*", "*", 200, 0, 0, 100, 2, 100, "Workspace default MDR (2.00%) and T+2 business days"),
        ("*", "RAZORPAY", "UPI", 200, 0, 0, 100, 2, 20, "Razorpay UPI contracted schedule (2.00%)"),
        ("*", "RAZORPAY", "CARD", 200, 0, 0, 100, 2, 20, "Razorpay Card contracted schedule (2.00%)"),
        ("*", "CASHFREE", "CARD", 200, 0, 0, 100, 2, 20, "Cashfree Card contracted schedule (2.00%)"),
        ("*", "PAYU", "CARD", 200, 0, 0, 100, 2, 20, "PayU Card contracted schedule (2.00%)"),
    ]
    for m_id, gw, ch, bps, fixed_p, amt_tol, fee_tol, win_days, prio, notes in default_entries:
        cur.execute(
            """
            INSERT INTO rule_entries (
                rule_version_id, merchant_id, gateway, payment_channel,
                fee_bps, fixed_fee_paise, amount_tolerance_paise, fee_tolerance_paise,
                settlement_window_days, priority, notes
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (rv_id, m_id, gw, ch, bps, fixed_p, amt_tol, fee_tol, win_days, prio, notes),
        )
    return rv_id


def _create_session(
    cur: psycopg.Cursor,
    user_id: UUID,
    workspace_id: UUID,
    user_agent: Optional[str],
    ip_address: Optional[str],
) -> Tuple[str, str]:
    settings = get_settings()
    raw_session = generate_random_token(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours)

    cur.execute(
        """
        INSERT INTO user_sessions (
            user_id, workspace_id, token_digest, csrf_token_digest,
            user_agent, ip_address, expires_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            user_id,
            workspace_id,
            digest_token(raw_session),
            "pending",
            (user_agent or "")[:250],
            (ip_address or "")[:64],
            expires_at,
        ),
    )
    session_id = cur.fetchone()["id"]
    raw_csrf = derive_session_csrf_token(session_id)
    cur.execute(
        "UPDATE user_sessions SET csrf_token_digest = %s WHERE id = %s",
        (digest_token(raw_csrf), session_id),
    )
    return raw_session, raw_csrf


def register_user(
    conn: psycopg.Connection,
    email: str,
    full_name: str,
    password: str,
    workspace_name: str,
    user_agent: Optional[str],
    ip_address: Optional[str],
) -> Tuple[Dict[str, Any], str, str]:
    norm_email = email.strip().lower()
    check_and_increment_rate_limit(conn, f"register:{ip_address or 'unknown'}")

    try:
        validate_password_strength(password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))

    pw_hash = hash_password(password)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE LOWER(email) = %s", (norm_email,))
        if cur.fetchone() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        cur.execute(
            """
            INSERT INTO users (email, full_name, password_hash)
            VALUES (%s, %s, %s)
            RETURNING id, email, full_name
            """,
            (norm_email, full_name.strip(), pw_hash),
        )
        user_row = cur.fetchone()
        slug = f"{_slugify(workspace_name)}-{str(user_row['id'])[:8]}"
        cur.execute(
            """
            INSERT INTO workspaces (name, slug, owner_user_id)
            VALUES (%s, %s, %s)
            RETURNING id, name, timezone
            """,
            (workspace_name.strip(), slug, user_row["id"]),
        )
        ws_row = cur.fetchone()
        cur.execute(
            """
            INSERT INTO workspace_members (workspace_id, user_id, role)
            VALUES (%s, %s, 'OWNER')
            """,
            (ws_row["id"], user_row["id"]),
        )
        _seed_default_rules(cur, ws_row["id"], user_row["id"])
        raw_session, raw_csrf = _create_session(cur, user_row["id"], ws_row["id"], user_agent, ip_address)

    return (
        {
            "id": user_row["id"],
            "email": user_row["email"],
            "full_name": user_row["full_name"],
            "workspace_id": ws_row["id"],
            "workspace_name": ws_row["name"],
            "workspace_role": "OWNER",
            "timezone": ws_row["timezone"],
            "csrf_token": raw_csrf,
        },
        raw_session,
        raw_csrf,
    )


def login_user(
    conn: psycopg.Connection,
    email: str,
    password: str,
    user_agent: Optional[str],
    ip_address: Optional[str],
) -> Tuple[Dict[str, Any], str, str]:
    norm_email = email.strip().lower()
    check_and_increment_rate_limit(conn, f"login_ip:{ip_address or 'unknown'}")
    check_and_increment_rate_limit(conn, f"login_acct:{norm_email}")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.email, u.full_name, u.password_hash, u.is_active,
                   wm.workspace_id, wm.role AS workspace_role,
                   w.name AS workspace_name, w.timezone
            FROM users u
            JOIN workspace_members wm ON wm.user_id = u.id
            JOIN workspaces w ON w.id = wm.workspace_id
            WHERE LOWER(u.email) = %s
            ORDER BY wm.created_at ASC
            LIMIT 1
            """,
            (norm_email,),
        )
        row = cur.fetchone()

        if row is None or not row["is_active"] or not verify_password(password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        reset_rate_limit(conn, f"login_acct:{norm_email}")
        raw_session, raw_csrf = _create_session(cur, row["id"], row["workspace_id"], user_agent, ip_address)

    return (
        {
            "id": row["id"],
            "email": row["email"],
            "full_name": row["full_name"],
            "workspace_id": row["workspace_id"],
            "workspace_name": row["workspace_name"],
            "workspace_role": row["workspace_role"],
            "timezone": row["timezone"],
            "csrf_token": raw_csrf,
        },
        raw_session,
        raw_csrf,
    )


def get_session_context(conn: psycopg.Connection, raw_session: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw_session:
        return None
    digest = digest_token(raw_session)
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id AS session_id, s.user_id, s.workspace_id, s.csrf_token_digest,
                   s.expires_at, s.revoked_at,
                   u.email, u.full_name, u.is_active,
                   w.name AS workspace_name, w.timezone,
                   wm.role AS workspace_role
            FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            JOIN workspaces w ON w.id = s.workspace_id
            JOIN workspace_members wm ON wm.workspace_id = s.workspace_id AND wm.user_id = s.user_id
            WHERE s.token_digest = %s
            """,
            (digest,),
        )
        row = cur.fetchone()
        if row is None or row["revoked_at"] is not None or row["expires_at"] <= now or not row["is_active"]:
            return None
        cur.execute("UPDATE user_sessions SET last_seen_at = %s WHERE id = %s", (now, row["session_id"]))
        return dict(row)


def logout_session(conn: psycopg.Connection, session_id: UUID) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE user_sessions SET revoked_at = NOW() WHERE id = %s AND revoked_at IS NULL",
            (session_id,),
        )


def list_user_sessions(conn: psycopg.Connection, user_id: UUID, current_session_id: UUID) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, created_at, last_seen_at, expires_at, user_agent, ip_address
            FROM user_sessions
            WHERE user_id = %s AND revoked_at IS NULL AND expires_at > NOW()
            ORDER BY last_seen_at DESC
            """,
            (user_id,),
        )
        rows = cur.fetchall()
        return [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "last_seen_at": r["last_seen_at"],
                "expires_at": r["expires_at"],
                "user_agent": r["user_agent"],
                "ip_address": r["ip_address"],
                "is_current": r["id"] == current_session_id,
            }
            for r in rows
        ]


def revoke_session_by_id(conn: psycopg.Connection, user_id: UUID, target_session_id: UUID) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions SET revoked_at = NOW()
            WHERE id = %s AND user_id = %s AND revoked_at IS NULL
            RETURNING id
            """,
            (target_session_id, user_id),
        )
        return cur.fetchone() is not None


def request_password_reset(conn: psycopg.Connection, email: str, ip_address: Optional[str]) -> None:
    settings = get_settings()
    norm_email = email.strip().lower()
    check_and_increment_rate_limit(conn, f"forgot_ip:{ip_address or 'unknown'}")

    with conn.cursor() as cur:
        cur.execute("SELECT id, email, is_active FROM users WHERE LOWER(email) = %s", (norm_email,))
        user = cur.fetchone()
        if user is None or not user["is_active"]:
            # Generic non-enumerating behavior
            return

        # Invalidate prior unused reset tokens for this user
        cur.execute(
            "UPDATE password_reset_tokens SET used_at = NOW() WHERE user_id = %s AND used_at IS NULL",
            (user["id"],),
        )
        raw_token = generate_random_token(32)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.reset_token_ttl_minutes)
        cur.execute(
            """
            INSERT INTO password_reset_tokens (user_id, token_digest, expires_at)
            VALUES (%s, %s, %s)
            """,
            (user["id"], digest_token(raw_token), expires_at),
        )

    reset_url = f"{settings.app_base_url.rstrip('/')}/reset-password?token={raw_token}"
    send_password_reset_email(user["email"], reset_url, settings.reset_token_ttl_minutes)


def execute_password_reset(
    conn: psycopg.Connection,
    raw_token: str,
    new_password: str,
    ip_address: Optional[str],
) -> None:
    check_and_increment_rate_limit(conn, f"reset_ip:{ip_address or 'unknown'}")
    try:
        validate_password_strength(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))

    token_hash = digest_token(raw_token)
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, expires_at, used_at
            FROM password_reset_tokens
            WHERE token_digest = %s
            FOR UPDATE
            """,
            (token_hash,),
        )
        row = cur.fetchone()
        if row is None or row["used_at"] is not None or row["expires_at"] <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password reset link is invalid or has expired.",
            )

        new_hash = hash_password(new_password)
        cur.execute(
            "UPDATE users SET password_hash = %s, updated_at = NOW() WHERE id = %s",
            (new_hash, row["user_id"]),
        )
        cur.execute(
            "UPDATE password_reset_tokens SET used_at = NOW() WHERE id = %s",
            (row["id"],),
        )
        # Revoke ALL active sessions upon password reset
        cur.execute(
            "UPDATE user_sessions SET revoked_at = NOW() WHERE user_id = %s AND revoked_at IS NULL",
            (row["user_id"],),
        )


def change_user_password(
    conn: psycopg.Connection,
    user_id: UUID,
    workspace_id: UUID,
    current_password: str,
    new_password: str,
    user_agent: Optional[str],
    ip_address: Optional[str],
) -> Tuple[str, str]:
    try:
        validate_password_strength(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))

    with conn.cursor() as cur:
        cur.execute("SELECT password_hash FROM users WHERE id = %s", (user_id,))
        row = cur.fetchone()
        if row is None or not verify_password(current_password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect.",
            )

        cur.execute(
            "UPDATE users SET password_hash = %s, updated_at = NOW() WHERE id = %s",
            (hash_password(new_password), user_id),
        )
        # Revoke all existing sessions and issue a fresh rotated session
        cur.execute(
            "UPDATE user_sessions SET revoked_at = NOW() WHERE user_id = %s AND revoked_at IS NULL",
            (user_id,),
        )
        return _create_session(cur, user_id, workspace_id, user_agent, ip_address)
