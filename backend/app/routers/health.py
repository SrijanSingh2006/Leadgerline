"""Health check router verifying database connectivity."""

from fastapi import APIRouter, Response, status

from app.db import get_db_conn

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check(response: Response) -> dict:
    try:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
        return {"status": "ok", "database": "connected"}
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "degraded", "database": "unreachable"}
