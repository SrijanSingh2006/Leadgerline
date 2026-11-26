"""CSV ingestion, validation, quarantine, idempotency, conflict detection, and atomic commit."""

import csv
import hashlib
import io
import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from fastapi import HTTPException, status

from app.config import get_settings
from app.schemas.imports import PreviewRowIssue, SourceType
from app.security import sanitize_filename
from app.services.demo_data import (
    BANK_HEADERS,
    GATEWAY_HEADERS,
    LEDGER_HEADERS,
    generate_demo_csvs,
)

IST = ZoneInfo("Asia/Kolkata")

EXPECTED_HEADERS: Dict[SourceType, List[str]] = {
    "payments_ledger": LEDGER_HEADERS,
    "gateway_settlements": GATEWAY_HEADERS,
    "bank_statements": BANK_HEADERS,
}

ALLOWED_CHANNELS = {"UPI", "CARD", "NETBANKING", "WALLET"}


def normalize_ref(raw: str) -> str:
    return "".join(ch for ch in (raw or "").strip().upper() if ch.isalnum())


def normalize_batch_ref(settlement_batch_id: str, bank_reference: str = "") -> Tuple[str, bool]:
    """Normalize batch key; return (norm_batch_ref, mapped_from_bank_ref)."""
    cleaned = (settlement_batch_id or "").strip()
    if cleaned:
        return normalize_ref(cleaned), False
    ref_up = (bank_reference or "").strip().upper()
    for prefix in ("NEFT-", "NEFT:", "NEFT ", "IMPS-", "IMPS:", "RTGS-", "RTGS:", "UTR-", "UTR:"):
        if ref_up.startswith(prefix):
            ref_up = ref_up[len(prefix):].strip()
            break
    return normalize_ref(ref_up), True


def parse_money_paise(raw_val: str, field_name: str, allow_negative: bool = False, allow_zero: bool = True) -> int:
    """Parse exact decimal rupee string into integer paise without floating-point drift."""
    text = (raw_val or "").strip()
    if not text:
        raise ValueError(f"{field_name} is required.")
    if any(ch in text.lower() for ch in ("e", "inf", "nan", ",")):
        raise ValueError(f"{field_name} must be a plain numeric decimal without commas or scientific notation ('{text}').")
    try:
        dec = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{field_name} is not a valid decimal number ('{text}').")

    if not dec.is_finite():
        raise ValueError(f"{field_name} must be finite.")
    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and exp < -2:
        raise ValueError(f"{field_name} cannot have more than 2 decimal places ('{text}').")

    paise = int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if not allow_negative and paise < 0:
        raise ValueError(f"{field_name} cannot be negative ('{text}').")
    if not allow_zero and paise == 0:
        raise ValueError(f"{field_name} cannot be zero.")
    if abs(paise) > 10_000_000_000:
        raise ValueError(f"{field_name} exceeds maximum supported amount.")
    return paise


def parse_ist_date(raw_val: str, field_name: str) -> date:
    """Parse YYYY-MM-DD or ISO datetime string normalized to Asia/Kolkata business date."""
    text = (raw_val or "").strip()
    if not text:
        raise ValueError(f"{field_name} is required.")
    if len(text) == 10:
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise ValueError(f"{field_name} must be YYYY-MM-DD ('{text}').")
    try:
        iso_text = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt.astimezone(IST).date()
    except ValueError:
        raise ValueError(f"{field_name} is not a valid ISO date or timestamp ('{text}').")


def _compute_row_fingerprint(source_type: SourceType, norm_row: Dict[str, Any]) -> str:
    payload = json.dumps({"source_type": source_type, **norm_row}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _parse_and_validate_csv(
    conn: psycopg.Connection,
    workspace_id: UUID,
    source_type: SourceType,
    raw_bytes: bytes,
) -> Tuple[List[Dict[str, Any]], List[PreviewRowIssue], int, int, int]:
    """Parse raw CSV bytes, validate schema & rows, detect conflicts & duplicates."""
    settings = get_settings()
    if len(raw_bytes) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded CSV file is empty.")
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum size of {settings.max_upload_bytes // (1024 * 1024)} MB.",
        )

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be UTF-8 encoded CSV.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CSV header row is missing.")

    cleaned_headers = [h.strip() for h in reader.fieldnames if h is not None]
    expected = EXPECTED_HEADERS[source_type]
    missing_cols = [col for col in expected if col not in cleaned_headers]
    if missing_cols:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Missing required column(s) for {source_type}: {', '.join(missing_cols)}",
        )

    # Load existing committed fingerprints for idempotency & conflict detection
    id_col = "bank_entry_id" if source_type == "bank_statements" else "source_entry_id"
    table_name = source_type
    existing_fingerprints: Dict[str, str] = {}
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {id_col} AS entry_id, row_fingerprint FROM {table_name} WHERE workspace_id = %s",
            (workspace_id,),
        )
        for row in cur.fetchall():
            existing_fingerprints[row["entry_id"]] = row["row_fingerprint"]

    valid_rows: List[Dict[str, Any]] = []
    issues: List[PreviewRowIssue] = []
    seen_in_file: Dict[str, str] = {}
    conflict_count = 0
    dup_existing_count = 0
    dup_in_file_count = 0
    total_rows = 0

    for idx, raw_row in enumerate(reader, start=2):
        if None in raw_row and raw_row[None]:
            total_rows += 1
            issues.append(
                PreviewRowIssue(
                    row_number=idx,
                    source_entry_id=None,
                    status="REJECTED",
                    error_code="EXTRA_COLUMNS",
                    message="Row has extra unmapped columns compared to CSV header.",
                    raw_payload={k: v for k, v in raw_row.items() if k is not None},
                )
            )
            continue

        total_rows += 1
        if total_rows > settings.max_upload_rows:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Row count exceeds maximum limit of {settings.max_upload_rows}.",
            )

        cleaned = {k.strip(): (v.strip() if isinstance(v, str) else "") for k, v in raw_row.items() if k is not None}
        entry_id = cleaned.get(id_col, "")

        try:
            if not entry_id:
                raise ValueError(f"{id_col} is required.")

            merchant_id = cleaned.get("merchant_id", "").upper()
            gateway = cleaned.get("gateway", "").upper()
            currency = cleaned.get("currency", "").upper()
            if not merchant_id:
                raise ValueError("merchant_id is required.")
            if not gateway:
                raise ValueError("gateway is required.")
            if currency != "INR":
                raise ValueError(f"Unsupported currency '{currency}'. Only INR is supported.")

            if source_type == "payments_ledger":
                pay_ref = cleaned.get("payment_reference", "")
                norm_pay_ref = normalize_ref(pay_ref)
                if not norm_pay_ref:
                    raise ValueError("payment_reference is required.")
                pay_date = parse_ist_date(cleaned.get("payment_date", ""), "payment_date")
                channel = cleaned.get("payment_channel", "").upper()
                if channel not in ALLOWED_CHANNELS:
                    raise ValueError(f"payment_channel must be one of {sorted(ALLOWED_CHANNELS)} ('{channel}').")
                gross_paise = parse_money_paise(cleaned.get("gross_amount", ""), "gross_amount", allow_negative=False, allow_zero=False)
                refund_paise = parse_money_paise(cleaned.get("refund_amount", ""), "refund_amount", allow_negative=False, allow_zero=True)
                norm_row = {
                    "source_entry_id": entry_id,
                    "merchant_id": merchant_id,
                    "gateway": gateway,
                    "payment_reference": pay_ref,
                    "norm_payment_ref": norm_pay_ref,
                    "payment_date": pay_date.isoformat(),
                    "payment_channel": channel,
                    "gross_paise": gross_paise,
                    "refund_paise": refund_paise,
                    "currency": currency,
                }
            elif source_type == "gateway_settlements":
                pay_ref = cleaned.get("payment_reference", "")
                norm_pay_ref = normalize_ref(pay_ref)
                if not norm_pay_ref:
                    raise ValueError("payment_reference is required.")
                pay_date = parse_ist_date(cleaned.get("payment_date", ""), "payment_date")
                batch_id = cleaned.get("settlement_batch_id", "")
                norm_b_ref, _ = normalize_batch_ref(batch_id, "")
                if not norm_b_ref:
                    raise ValueError("settlement_batch_id is required.")
                gross_paise = parse_money_paise(cleaned.get("gross_amount", ""), "gross_amount", allow_negative=False, allow_zero=False)
                fee_paise = parse_money_paise(cleaned.get("fee_amount", ""), "fee_amount", allow_negative=False, allow_zero=True)
                refund_paise = parse_money_paise(cleaned.get("refund_amount", ""), "refund_amount", allow_negative=False, allow_zero=True)
                adj_paise = parse_money_paise(cleaned.get("adjustment_amount", ""), "adjustment_amount", allow_negative=True, allow_zero=True)
                norm_row = {
                    "source_entry_id": entry_id,
                    "merchant_id": merchant_id,
                    "gateway": gateway,
                    "payment_reference": pay_ref,
                    "norm_payment_ref": norm_pay_ref,
                    "payment_date": pay_date.isoformat(),
                    "settlement_batch_id": batch_id,
                    "norm_batch_ref": norm_b_ref,
                    "gross_paise": gross_paise,
                    "fee_paise": fee_paise,
                    "refund_paise": refund_paise,
                    "adjustment_paise": adj_paise,
                    "currency": currency,
                }
            else:  # bank_statements
                batch_id = cleaned.get("settlement_batch_id", "")
                bank_ref = cleaned.get("bank_reference", "")
                norm_b_ref, mapped = normalize_batch_ref(batch_id, bank_ref)
                if not norm_b_ref:
                    raise ValueError("Either settlement_batch_id or mappable bank_reference is required.")
                post_date = parse_ist_date(cleaned.get("posting_date", ""), "posting_date")
                deposit_paise = parse_money_paise(cleaned.get("deposit_amount", ""), "deposit_amount", allow_negative=True, allow_zero=False)
                norm_row = {
                    "bank_entry_id": entry_id,
                    "merchant_id": merchant_id,
                    "gateway": gateway,
                    "settlement_batch_id": batch_id,
                    "bank_reference": bank_ref,
                    "norm_batch_ref": norm_b_ref,
                    "mapped_from_bank_ref": mapped,
                    "posting_date": post_date.isoformat(),
                    "deposit_paise": deposit_paise,
                    "currency": currency,
                }

            fp = _compute_row_fingerprint(source_type, norm_row)
            norm_row["row_fingerprint"] = fp

            # Conflict & duplicate checks on source entry ID
            if entry_id in seen_in_file:
                if seen_in_file[entry_id] == fp:
                    dup_in_file_count += 1
                    issues.append(
                        PreviewRowIssue(
                            row_number=idx,
                            source_entry_id=entry_id,
                            status="DUPLICATE_IN_FILE",
                            error_code="DUPLICATE_IN_FILE",
                            message=f"Duplicate identical {id_col} '{entry_id}' in the same file (skipped).",
                            raw_payload=cleaned,
                        )
                    )
                else:
                    conflict_count += 1
                    issues.append(
                        PreviewRowIssue(
                            row_number=idx,
                            source_entry_id=entry_id,
                            status="CONFLICT",
                            error_code="IN_FILE_ID_CONFLICT",
                            message=f"Conflicting duplicate {id_col} '{entry_id}' with different values in the same file.",
                            raw_payload=cleaned,
                        )
                    )
                continue

            if entry_id in existing_fingerprints:
                if existing_fingerprints[entry_id] == fp:
                    dup_existing_count += 1
                    issues.append(
                        PreviewRowIssue(
                            row_number=idx,
                            source_entry_id=entry_id,
                            status="DUPLICATE_EXISTING",
                            error_code="ALREADY_COMMITTED",
                            message=f"{id_col} '{entry_id}' already committed with identical payload (idempotent skip).",
                            raw_payload=cleaned,
                        )
                    )
                else:
                    conflict_count += 1
                    issues.append(
                        PreviewRowIssue(
                            row_number=idx,
                            source_entry_id=entry_id,
                            status="CONFLICT",
                            error_code="SOURCE_ID_CONFLICT",
                            message=f"Conflict: {id_col} '{entry_id}' already exists with different values. Committed source preserved.",
                            raw_payload=cleaned,
                        )
                    )
                continue

            seen_in_file[entry_id] = fp
            valid_rows.append(norm_row)

        except ValueError as exc:
            issues.append(
                PreviewRowIssue(
                    row_number=idx,
                    source_entry_id=entry_id or None,
                    status="REJECTED",
                    error_code="VALIDATION_ERROR",
                    message=str(exc),
                    raw_payload=cleaned,
                )
            )

    if total_rows == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CSV file contains header only and 0 data rows.")

    return valid_rows, issues, total_rows, conflict_count, dup_existing_count, dup_in_file_count


def create_import_preview(
    conn: psycopg.Connection,
    workspace_id: UUID,
    user_id: UUID,
    source_type: SourceType,
    filename: str,
    raw_bytes: bytes,
) -> Dict[str, Any]:
    safe_name = sanitize_filename(filename)
    file_hash = hashlib.sha256(raw_bytes).hexdigest()

    # Check if exact same file hash was already committed
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, total_rows, accepted_rows, rejected_rows, conflict_rows, duplicate_in_file_rows
            FROM import_batches
            WHERE workspace_id = %s AND source_type = %s AND file_hash = %s AND status = 'COMMITTED'
            ORDER BY id DESC LIMIT 1
            """,
            (workspace_id, source_type, file_hash),
        )
        existing = cur.fetchone()
        if existing is not None:
            return {
                "import_batch_id": existing["id"],
                "source_type": source_type,
                "filename": safe_name,
                "file_hash": file_hash,
                "status": "COMMITTED",
                "already_committed_identical": True,
                "existing_batch_id": existing["id"],
                "total_rows": existing["total_rows"],
                "accepted_rows": 0,
                "rejected_rows": 0,
                "conflict_rows": 0,
                "duplicate_existing_rows": existing["accepted_rows"],
                "duplicate_in_file_rows": 0,
                "sample_valid_rows": [],
                "issues": [
                    {
                        "row_number": 0,
                        "source_entry_id": None,
                        "status": "DUPLICATE_EXISTING",
                        "error_code": "IDENTICAL_FILE_COMMITTED",
                        "message": f"Identical file (SHA-256 {file_hash[:12]}...) was already committed in batch #{existing['id']}. No duplicate rows will be added.",
                        "raw_payload": {},
                    }
                ],
            }

    valid_rows, issues, total_rows, conflict_count, dup_existing_count, dup_in_file_count = _parse_and_validate_csv(
        conn, workspace_id, source_type, raw_bytes
    )
    rejected_count = sum(1 for i in issues if i.status == "REJECTED")

    preview_payload = {
        "valid_rows": valid_rows,
        "issues": [i.model_dump() for i in issues],
        "duplicate_existing_rows": dup_existing_count,
    }

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO import_batches (
                workspace_id, source_type, filename, file_hash, status,
                total_rows, accepted_rows, rejected_rows, conflict_rows, duplicate_in_file_rows,
                preview_payload, uploaded_by
            ) VALUES (%s, %s, %s, %s, 'PREVIEW', %s, %s, %s, %s, %s, %s::jsonb, %s)
            RETURNING id
            """,
            (
                workspace_id,
                source_type,
                safe_name,
                file_hash,
                total_rows,
                len(valid_rows),
                rejected_count,
                conflict_count,
                dup_in_file_count,
                json.dumps(preview_payload),
                user_id,
            ),
        )
        batch_id = cur.fetchone()["id"]

    return {
        "import_batch_id": batch_id,
        "source_type": source_type,
        "filename": safe_name,
        "file_hash": file_hash,
        "status": "PREVIEW",
        "already_committed_identical": False,
        "existing_batch_id": None,
        "total_rows": total_rows,
        "accepted_rows": len(valid_rows),
        "rejected_rows": rejected_count,
        "conflict_rows": conflict_count,
        "duplicate_existing_rows": dup_existing_count,
        "duplicate_in_file_rows": dup_in_file_count,
        "sample_valid_rows": valid_rows[:25],
        "issues": [i.model_dump() for i in issues[:200]],
    }


def confirm_import_batch(conn: psycopg.Connection, workspace_id: UUID, batch_id: int) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, source_type, filename, file_hash, status, preview_payload,
                   total_rows, accepted_rows, rejected_rows, conflict_rows, duplicate_in_file_rows
            FROM import_batches
            WHERE id = %s AND workspace_id = %s
            FOR UPDATE
            """,
            (batch_id, workspace_id),
        )
        batch = cur.fetchone()
        if batch is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
        if batch["status"] == "COMMITTED":
            return {"import_batch_id": batch["id"], "status": "COMMITTED", "accepted_rows": batch["accepted_rows"]}
        if batch["status"] != "PREVIEW":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot confirm import in status '{batch['status']}'.",
            )

        payload = batch["preview_payload"] or {}
        valid_rows: List[Dict[str, Any]] = payload.get("valid_rows", [])
        issues: List[Dict[str, Any]] = payload.get("issues", [])
        source_type = batch["source_type"]

        # Persist quarantine rows for auditability (REJECTED and CONFLICT)
        quarantine_rows = [i for i in issues if i.get("status") in ("REJECTED", "CONFLICT")]
        if quarantine_rows:
            cur.executemany(
                """
                INSERT INTO import_quarantine_rows (
                    import_batch_id, workspace_id, row_number, source_entry_id,
                    error_code, quarantine_reason, raw_payload
                ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                [
                    (
                        batch_id,
                        workspace_id,
                        q["row_number"],
                        q.get("source_entry_id"),
                        q["error_code"],
                        q["message"],
                        json.dumps(q.get("raw_payload", {})),
                    )
                    for q in quarantine_rows
                ],
            )

        if valid_rows:
            if source_type == "payments_ledger":
                cur.executemany(
                    """
                    INSERT INTO payments_ledger (
                        workspace_id, import_batch_id, source_entry_id, merchant_id, gateway,
                        payment_reference, norm_payment_ref, payment_date, payment_channel,
                        gross_paise, refund_paise, currency, row_fingerprint
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            workspace_id,
                            batch_id,
                            r["source_entry_id"],
                            r["merchant_id"],
                            r["gateway"],
                            r["payment_reference"],
                            r["norm_payment_ref"],
                            r["payment_date"],
                            r["payment_channel"],
                            r["gross_paise"],
                            r["refund_paise"],
                            r["currency"],
                            r["row_fingerprint"],
                        )
                        for r in valid_rows
                    ],
                )
            elif source_type == "gateway_settlements":
                cur.executemany(
                    """
                    INSERT INTO gateway_settlements (
                        workspace_id, import_batch_id, source_entry_id, merchant_id, gateway,
                        payment_reference, norm_payment_ref, payment_date,
                        settlement_batch_id, norm_batch_ref,
                        gross_paise, fee_paise, refund_paise, adjustment_paise,
                        currency, row_fingerprint
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            workspace_id,
                            batch_id,
                            r["source_entry_id"],
                            r["merchant_id"],
                            r["gateway"],
                            r["payment_reference"],
                            r["norm_payment_ref"],
                            r["payment_date"],
                            r["settlement_batch_id"],
                            r["norm_batch_ref"],
                            r["gross_paise"],
                            r["fee_paise"],
                            r["refund_paise"],
                            r["adjustment_paise"],
                            r["currency"],
                            r["row_fingerprint"],
                        )
                        for r in valid_rows
                    ],
                )
            else:
                cur.executemany(
                    """
                    INSERT INTO bank_statements (
                        workspace_id, import_batch_id, bank_entry_id, merchant_id, gateway,
                        settlement_batch_id, bank_reference, norm_batch_ref, mapped_from_bank_ref,
                        posting_date, deposit_paise, currency, row_fingerprint
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            workspace_id,
                            batch_id,
                            r["bank_entry_id"],
                            r["merchant_id"],
                            r["gateway"],
                            r["settlement_batch_id"],
                            r["bank_reference"],
                            r["norm_batch_ref"],
                            r["mapped_from_bank_ref"],
                            r["posting_date"],
                            r["deposit_paise"],
                            r["currency"],
                            r["row_fingerprint"],
                        )
                        for r in valid_rows
                    ],
                )

        cur.execute(
            """
            UPDATE import_batches
            SET status = 'COMMITTED',
                committed_at = NOW(),
                preview_payload = NULL
            WHERE id = %s
            """,
            (batch_id,),
        )

    return {
        "import_batch_id": batch_id,
        "source_type": source_type,
        "status": "COMMITTED",
        "accepted_rows": len(valid_rows),
        "quarantined_rows": len(quarantine_rows),
    }


def cancel_import_batch(conn: psycopg.Connection, workspace_id: UUID, batch_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE import_batches
            SET status = 'CANCELLED', preview_payload = NULL
            WHERE id = %s AND workspace_id = %s AND status = 'PREVIEW'
            RETURNING id
            """,
            (batch_id, workspace_id),
        )
        if cur.fetchone() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preview import batch not found.")


def list_import_batches(conn: psycopg.Connection, workspace_id: UUID) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ib.id, ib.workspace_id, ib.source_type, ib.filename, ib.file_hash, ib.status,
                   ib.total_rows, ib.accepted_rows, ib.rejected_rows, ib.conflict_rows,
                   ib.duplicate_in_file_rows, ib.error_summary, u.email AS uploaded_by_email,
                   ib.created_at, ib.committed_at
            FROM import_batches ib
            JOIN users u ON u.id = ib.uploaded_by
            WHERE ib.workspace_id = %s
            ORDER BY ib.created_at DESC, ib.id DESC
            LIMIT 100
            """,
            (workspace_id,),
        )
        return [dict(r) for r in cur.fetchall()]


def list_quarantine_rows(conn: psycopg.Connection, workspace_id: UUID, batch_id: int) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, row_number, source_entry_id, error_code, quarantine_reason, raw_payload, created_at
            FROM import_quarantine_rows
            WHERE workspace_id = %s AND import_batch_id = %s
            ORDER BY row_number ASC
            LIMIT 500
            """,
            (workspace_id, batch_id),
        )
        return [dict(r) for r in cur.fetchall()]


def load_demo_dataset_into_workspace(
    conn: psycopg.Connection,
    workspace_id: UUID,
    user_id: UUID,
) -> Dict[str, Any]:
    """Load the synthetic demo dataset into the workspace using the standard import pipeline."""
    csvs = generate_demo_csvs()
    results = {}
    for source_type, filename in (
        ("payments_ledger", "payments_ledger_demo.csv"),
        ("gateway_settlements", "gateway_settlements_demo.csv"),
        ("bank_statements", "bank_statements_demo.csv"),
    ):
        preview = create_import_preview(
            conn, workspace_id, user_id, source_type, filename, csvs[source_type].encode("utf-8")
        )
        if not preview["already_committed_identical"]:
            confirmed = confirm_import_batch(conn, workspace_id, preview["import_batch_id"])
            results[source_type] = confirmed
        else:
            results[source_type] = {
                "import_batch_id": preview["import_batch_id"],
                "status": "ALREADY_LOADED",
                "accepted_rows": 0,
            }
    return results
