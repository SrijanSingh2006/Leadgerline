"""Authorized CSV and XLSX report downloads."""

from typing import Dict, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.db import get_db_conn
from app.routers.auth import get_current_user
from app.services.report_service import export_csv_report, export_xlsx_report

router = APIRouter(prefix="/api/reports", tags=["reports"])

ReportType = Literal[
    "finance_summary",
    "payment_results",
    "settlement_results",
    "exceptions",
    "control_workbook",
]


@router.get("/download")
def download_report(
    run_id: UUID = Query(...),
    report_type: ReportType = Query(...),
    fmt: Literal["csv", "xlsx"] = Query(default="csv"),
    user: Dict = Depends(get_current_user),
) -> Response:
    short_id = str(run_id)[:8]
    with get_db_conn() as conn:
        if fmt == "csv" and report_type != "control_workbook":
            payload = export_csv_report(conn, user["workspace_id"], run_id, report_type)
            filename = f"ledgerline_{report_type}_{short_id}.csv"
            return Response(
                content=payload,
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
        payload = export_xlsx_report(conn, user["workspace_id"], run_id, report_type)
        filename = f"ledgerline_{report_type}_{short_id}.xlsx"
        return Response(
            content=payload,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
