"""Security utilities: Argon2id hashing, token digests, CSRF, rate limiting, and export sanitization."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import HTTPException, Request, status

from app.config import get_settings

_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

SESSION_COOKIE_NAME = "ledgerline_session"
CSRF_HEADER_NAME = "x-csrf-token"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def hash_password(password: str) -> str:
    """Hash a password with Argon2id."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def validate_password_strength(password: str) -> None:
    """Enforce password length and complexity requirements."""
    if len(password) < 10 or len(password) > 128:
        raise ValueError("Password must be between 10 and 128 characters long.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must include at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must include at least one lowercase letter.")
    if not re.search(r"[0-9]", password):
        raise ValueError("Password must include at least one digit.")


def generate_random_token(nbytes: int = 32) -> str:
    """Generate a cryptographically random URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def digest_token(raw_token: str) -> str:
    """Return a keyed SHA-256 hex digest (using HMAC with app secret or SHA-256) for DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def derive_session_csrf_token(session_id: object) -> str:
    """Derive a deterministic, session-bound CSRF token using HMAC-SHA256 and SESSION_SECRET."""
    settings = get_settings()
    return hmac.new(
        settings.session_secret.encode("utf-8"),
        f"csrf:{session_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_token_digest(raw_token: str, expected_digest: str) -> bool:
    """Constant-time comparison of token digest."""
    if not raw_token or not expected_digest:
        return False
    return hmac.compare_digest(digest_token(raw_token), expected_digest)


def sanitize_spreadsheet_text(value: object) -> str:
    """Prevent spreadsheet formula injection (CSV/XLSX) on untrusted string fields."""
    if value is None:
        return ""
    text = str(value)
    if text and (text[0] in FORMULA_PREFIXES or text.lstrip()[:1] in ("=", "@")):
        return "'" + text
    return text


def sanitize_filename(filename: str) -> str:
    """Strip directory paths and control characters from uploaded filenames."""
    base = filename.replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r"[^\w.\- ]+", "_", base).strip()
    return cleaned[:120] or "upload.csv"


def verify_request_origin(request: Request) -> None:
    """Validate Origin/Referer header on state-changing browser requests."""
    import os

    settings = get_settings()
    allowed = set(settings.allowed_origins_list)
    allowed.add(settings.app_base_url.rstrip("/"))
    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
        allowed.add(render_url)
    # Also allow the request's own host origin (honoring reverse proxy TLS proto)
    host_header = request.headers.get("host")
    if host_header:
        fwd_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
        scheme = fwd_proto or request.url.scheme or "http"
        allowed.add(f"{scheme}://{host_header}")

    origin = request.headers.get("origin")
    if origin:
        if origin.rstrip("/") not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin state-changing request rejected.",
            )
        return

    referer = request.headers.get("referer")
    if referer:
        parsed = urlparse(referer)
        ref_origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        if ref_origin not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin referer rejected.",
            )


def check_and_increment_rate_limit(
    _conn: psycopg.Connection,
    bucket_key: str,
    max_attempts: Optional[int] = None,
    window_seconds: Optional[int] = None,
) -> None:
    """PostgreSQL-backed rate limiter committed independently so 401/422 rollbacks preserve attempt counts."""
    from app.db import get_pool

    settings = get_settings()
    limit = max_attempts or settings.auth_rate_limit_max_attempts
    window = window_seconds or settings.auth_rate_limit_window_seconds
    now = datetime.now(timezone.utc)

    with get_pool().connection() as rl_conn:
        try:
            with rl_conn.cursor() as cur:
                cur.execute(
                    "SELECT attempt_count, window_started_at, blocked_until FROM auth_rate_limits WHERE bucket_key = %s FOR UPDATE",
                    (bucket_key,),
                )
                row = cur.fetchone()
                if row is None:
                    cur.execute(
                        "INSERT INTO auth_rate_limits (bucket_key, attempt_count, window_started_at, blocked_until) VALUES (%s, 1, %s, NULL)",
                        (bucket_key, now),
                    )
                    rl_conn.commit()
                    return

                if row["blocked_until"] and row["blocked_until"] > now:
                    retry_after = max(1, int((row["blocked_until"] - now).total_seconds()))
                    rl_conn.commit()
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"Too many attempts. Please try again in {retry_after} seconds.",
                        headers={"Retry-After": str(retry_after)},
                    )

                if now - row["window_started_at"] > timedelta(seconds=window):
                    cur.execute(
                        "UPDATE auth_rate_limits SET attempt_count = 1, window_started_at = %s, blocked_until = NULL WHERE bucket_key = %s",
                        (now, bucket_key),
                    )
                    rl_conn.commit()
                    return

                new_count = row["attempt_count"] + 1
                blocked_until = now + timedelta(seconds=window) if new_count > limit else None
                cur.execute(
                    "UPDATE auth_rate_limits SET attempt_count = %s, blocked_until = %s WHERE bucket_key = %s",
                    (new_count, blocked_until, bucket_key),
                )
                rl_conn.commit()
                if blocked_until is not None:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"Rate limit exceeded. Try again in {window} seconds.",
                        headers={"Retry-After": str(window)},
                    )
        except HTTPException:
            raise
        except Exception:
            rl_conn.rollback()
            raise


def reset_rate_limit(_conn: psycopg.Connection, bucket_key: str) -> None:
    """Clear a rate limit bucket after successful authentication."""
    from app.db import get_pool

    with get_pool().connection() as rl_conn:
        with rl_conn.cursor() as cur:
            cur.execute("DELETE FROM auth_rate_limits WHERE bucket_key = %s", (bucket_key,))
        rl_conn.commit()
