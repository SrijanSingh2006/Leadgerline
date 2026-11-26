"""CSV import endpoints: template download, preview, confirm, cancel, demo load, history."""

from typing import Dict, List

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile

from app.db import get_db_conn
from app.routers.auth import get_current_user
from app.schemas.imports import (
    ImportBatchOut,
    ImportPreviewResponse,
    QuarantineRowOut,
    SourceType,
)
from app.services.demo_data import generate_demo_csvs, generate_template_csv
from app.services.import_service import (
    cancel_import_batch,
    confirm_import_batch,
    create_import_preview,
    list_import_batches,
    list_quarantine_rows,
    load_demo_dataset_into_workspace,
)

router = APIRouter(prefix="/api/imports", tags=["imports"])


@router.get("/templates/{source_type}")
def download_template(source_type: SourceType, user: Dict = Depends(get_current_user)) -> Response:
    filename, content = generate_template_csv(source_type)
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/demo-late-statement")
def download_demo_late_statement(user: Dict = Depends(get_current_user)) -> Response:
    csvs = generate_demo_csvs()
    return Response(
        content=csvs["bank_statements_late_arrival"].encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="bank_statements_late_arrival.csv"'},
    )


@router.post("/preview", response_model=ImportPreviewResponse)
async def preview_csv_upload(
    source_type: SourceType = Form(...),
    file: UploadFile = File(...),
    user: Dict = Depends(get_current_user),
) -> ImportPreviewResponse:
    raw_bytes = await file.read()
    with get_db_conn() as conn:
        result = create_import_preview(
            conn,
            workspace_id=user["workspace_id"],
            user_id=user["user_id"],
            source_type=source_type,
            filename=file.filename or f"{source_type}.csv",
            raw_bytes=raw_bytes,
        )
    return ImportPreviewResponse(**result)


@router.post("/{batch_id}/confirm")
def confirm_import(batch_id: int, user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        return confirm_import_batch(conn, user["workspace_id"], batch_id)


@router.post("/{batch_id}/cancel")
def cancel_import(batch_id: int, user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        cancel_import_batch(conn, user["workspace_id"], batch_id)
    return {"message": "Import preview cancelled."}


@router.post("/load-demo")
def load_demo_data(user: Dict = Depends(get_current_user)) -> dict:
    with get_db_conn() as conn:
        results = load_demo_dataset_into_workspace(conn, user["workspace_id"], user["user_id"])
    return {
        "message": "Synthetic demo feeds loaded into workspace.",
        "synthetic_notice": "All demo records are synthetic.",
        "batches": results,
    }


@router.get("", response_model=List[ImportBatchOut])
def get_import_history(user: Dict = Depends(get_current_user)) -> List[ImportBatchOut]:
    with get_db_conn() as conn:
        rows = list_import_batches(conn, user["workspace_id"])
    return [ImportBatchOut(**r) for r in rows]


@router.get("/{batch_id}/quarantine", response_model=List[QuarantineRowOut])
def get_batch_quarantine(batch_id: int, user: Dict = Depends(get_current_user)) -> List[QuarantineRowOut]:
    with get_db_conn() as conn:
        rows = list_quarantine_rows(conn, user["workspace_id"], batch_id)
    return [QuarantineRowOut(**r) for r in rows]
