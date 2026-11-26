"""Authentication dependencies and endpoints."""

import hmac
from typing import Dict, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.config import get_settings
from app.db import get_db_conn
from app.schemas.auth import (
    AuthUserOut,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionItemOut,
)
from app.security import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    derive_session_csrf_token,
    digest_token,
    verify_request_origin,
)
from app.services.auth_service import (
    change_user_password,
    execute_password_reset,
    get_session_context,
    list_user_sessions,
    login_user,
    logout_session,
    register_user,
    request_password_reset,
    revoke_session_by_id,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_session_cookie(response: Response, raw_session: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def get_current_user(request: Request) -> Dict:
    raw_session = request.cookies.get(SESSION_COOKIE_NAME)
    if not raw_session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    with get_db_conn() as conn:
        ctx = get_session_context(conn, raw_session)
        if ctx is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired or revoked.")

    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        verify_request_origin(request)
        csrf_header = request.headers.get(CSRF_HEADER_NAME, "")
        if not csrf_header or not hmac.compare_digest(digest_token(csrf_header), ctx["csrf_token_digest"]):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or missing CSRF token.")

    return ctx


@router.post("/register", response_model=AuthUserOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, response: Response) -> AuthUserOut:
    verify_request_origin(request)
    ip_addr = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    with get_db_conn() as conn:
        user_data, raw_session, _ = register_user(
            conn,
            email=payload.email,
            full_name=payload.full_name,
            password=payload.password,
            workspace_name=payload.workspace_name,
            user_agent=ua,
            ip_address=ip_addr,
        )
    _set_session_cookie(response, raw_session)
    return AuthUserOut(**user_data)


@router.post("/login", response_model=AuthUserOut)
def login(payload: LoginRequest, request: Request, response: Response) -> AuthUserOut:
    verify_request_origin(request)
    ip_addr = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    with get_db_conn() as conn:
        user_data, raw_session, _ = login_user(
            conn,
            email=payload.email,
            password=payload.password,
            user_agent=ua,
            ip_address=ip_addr,
        )
    _set_session_cookie(response, raw_session)
    return AuthUserOut(**user_data)


@router.post("/logout")
def logout(response: Response, user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        logout_session(conn, user["session_id"])
    _clear_session_cookie(response)
    return {"message": "Logged out successfully."}


@router.get("/session")
def session_status(request: Request) -> dict:
    """Non-throwing session probe for SPA boot so unauthenticated routes avoid 401 console noise."""
    raw_session = request.cookies.get(SESSION_COOKIE_NAME)
    if not raw_session:
        return {"authenticated": False, "user": None}
    with get_db_conn() as conn:
        ctx = get_session_context(conn, raw_session)
    if ctx is None:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": AuthUserOut(
            id=ctx["user_id"],
            email=ctx["email"],
            full_name=ctx["full_name"],
            workspace_id=ctx["workspace_id"],
            workspace_name=ctx["workspace_name"],
            workspace_role=ctx["workspace_role"],
            timezone=ctx["timezone"],
            csrf_token=derive_session_csrf_token(ctx["session_id"]),
        ).model_dump(),
    }


@router.get("/me", response_model=AuthUserOut)
def me(user: Dict = Depends(get_current_user)) -> AuthUserOut:
    csrf_token = derive_session_csrf_token(user["session_id"])
    return AuthUserOut(
        id=user["user_id"],
        email=user["email"],
        full_name=user["full_name"],
        workspace_id=user["workspace_id"],
        workspace_name=user["workspace_name"],
        workspace_role=user["workspace_role"],
        timezone=user["timezone"],
        csrf_token=csrf_token,
    )


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, request: Request) -> dict:
    verify_request_origin(request)
    ip_addr = request.client.host if request.client else None
    with get_db_conn() as conn:
        request_password_reset(conn, payload.email, ip_addr)
    return {
        "message": "If an account exists for that email address, a password reset link has been sent."
    }


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, request: Request) -> dict:
    verify_request_origin(request)
    ip_addr = request.client.host if request.client else None
    with get_db_conn() as conn:
        execute_password_reset(conn, payload.token, payload.new_password, ip_addr)
    return {"message": "Password reset successful. Please sign in with your new password."}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: Dict = Depends(get_current_user),
) -> dict:
    ip_addr = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    with get_db_conn() as conn:
        raw_session, new_csrf = change_user_password(
            conn,
            user_id=user["user_id"],
            workspace_id=user["workspace_id"],
            current_password=payload.current_password,
            new_password=payload.new_password,
            user_agent=ua,
            ip_address=ip_addr,
        )
    _set_session_cookie(response, raw_session)
    return {"message": "Password updated and prior sessions revoked.", "csrf_token": new_csrf}


@router.get("/sessions", response_model=List[SessionItemOut])
def get_sessions(user: Dict = Depends(get_current_user)) -> List[SessionItemOut]:
    with get_db_conn() as conn:
        rows = list_user_sessions(conn, user["user_id"], user["session_id"])
    return [SessionItemOut(**r) for r in rows]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: UUID, user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        ok = revoke_session_by_id(conn, user["user_id"], session_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active session not found.")
    return {"message": "Session revoked."}
