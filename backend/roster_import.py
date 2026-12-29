"""CSV and XLSX student roster parsing, validation, preview, and import."""

import csv
import io
import os
import re
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth import hash_password
from models import Batch, StudentEnrollment, User

DEFAULT_PASSWORD = os.getenv("STUDENT_DEFAULT_PASSWORD", "student123")
MAX_ROSTER_FILE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_ROSTER_ROWS = 5_000
ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
REG_NO_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]*$")


def _cell_to_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_roster_file(filename: str, content: bytes) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """Parse a CSV or XLSX file into normalized headers and (row_number, row_dict) tuples.

    Raises ValueError on unsupported file type, invalid encoding/format, missing headers,
    or exceeding size/row limits.
    """
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type. Upload a .csv or .xlsx file.")
    if not content:
        raise ValueError("Uploaded file is empty.")
    if len(content) > MAX_ROSTER_FILE_BYTES:
        raise ValueError("Uploaded file exceeds the 5 MB limit.")

    if ext == ".csv":
        raw_rows = _parse_csv(content)
    else:
        raw_rows = _parse_xlsx(content)

    if not raw_rows:
        raise ValueError("Uploaded file has no header row.")

    headers = [_cell_to_str(h).lower() for h in raw_rows[0]]
    required = {"reg_no", "name"}
    if not required.issubset(set(headers)):
        missing = sorted(required - set(headers))
        raise ValueError(f"Missing required column(s): {', '.join(missing)}. Required columns: reg_no, name.")

    data_rows: list[tuple[int, dict[str, str]]] = []
    for idx, values in enumerate(raw_rows[1:], start=2):
        row_dict: dict[str, str] = {}
        has_any_value = False
        for col_idx, col_name in enumerate(headers):
            if not col_name:
                continue
            cell = _cell_to_str(values[col_idx]) if col_idx < len(values) else ""
            if cell:
                has_any_value = True
            row_dict[col_name] = cell
        if not has_any_value:
            continue
        data_rows.append((idx, row_dict))
        if len(data_rows) > MAX_ROSTER_ROWS:
            raise ValueError(f"Uploaded file exceeds the maximum of {MAX_ROSTER_ROWS} rows.")

    return headers, data_rows


def _parse_csv(content: bytes) -> list[list[str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be UTF-8 encoded.") from exc
    reader = csv.reader(io.StringIO(text, newline=""))
    return list(reader)


def _parse_xlsx(content: bytes) -> list[list[object]]:
    wb = None
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.active
        return [list(row) for row in ws.iter_rows(values_only=True)]
    except Exception as exc:
        raise ValueError(f"Invalid XLSX file: {exc}") from exc
    finally:
        if wb is not None:
            wb.close()


def _resolve_batch(
    db: Session,
    row: dict[str, str],
    default_batch: Optional[Batch],
    batches_by_id: dict[int, Batch],
    batches_by_name: dict[str, list[Batch]],
) -> tuple[Optional[Batch], Optional[str]]:
    """Return (resolved_batch, error_reason). Returns (None, None) when no batch is requested."""
    raw_batch_id = row.get("batch_id", "")
    raw_batch_name = row.get("batch_name", "")

    if raw_batch_id:
        try:
            bid = int(raw_batch_id)
        except ValueError:
            return None, f"Invalid batch_id '{raw_batch_id}'."
        batch = batches_by_id.get(bid)
        if batch is None:
            return None, f"Batch ID {bid} not found."
        if not batch.is_active:
            return None, f"Batch '{batch.name}' (ID {bid}) is inactive."
        return batch, None

    if raw_batch_name:
        matches = batches_by_name.get(raw_batch_name.lower(), [])
        if not matches:
            return None, f"Batch '{raw_batch_name}' not found."
        if len(matches) > 1:
            return None, f"Batch name '{raw_batch_name}' is ambiguous across academic years; specify batch_id."
        batch = matches[0]
        if not batch.is_active:
            return None, f"Batch '{batch.name}' is inactive."
        return batch, None

    return default_batch, None


def process_roster(
    db: Session,
    filename: str,
    content: bytes,
    default_batch_id: Optional[int] = None,
    commit: bool = False,
) -> dict:
    """Validate and optionally import student roster rows from CSV/XLSX.

    When commit=False, performs a dry-run preview without modifying the database.
    Raises ValueError for file-level validation errors.
    Raises LookupError when default_batch_id does not exist.
    """
    _, data_rows = parse_roster_file(filename, content)

    all_batches = db.query(Batch).all()
    batches_by_id: dict[int, Batch] = {b.id: b for b in all_batches}
    batches_by_name: dict[str, list[Batch]] = {}
    for b in all_batches:
        batches_by_name.setdefault(b.name.strip().lower(), []).append(b)

    default_batch: Optional[Batch] = None
    if default_batch_id is not None:
        default_batch = batches_by_id.get(default_batch_id)
        if default_batch is None:
            raise LookupError(f"Default batch ID {default_batch_id} not found.")
        if not default_batch.is_active:
            raise ValueError(f"Default batch '{default_batch.name}' is inactive.")

    seen_reg_nos: dict[str, int] = {}
    records: list[dict] = []
    successful_count = 0
    skipped_count = 0
    failed_count = 0
    created_users_count = 0
    enrolled_count = 0

    for row_number, row in data_rows:
        reg_no = row.get("reg_no", "").strip().upper()
        name = row.get("name", "").strip()
        password = row.get("password", "").strip()

        def _fail(reason: str, batch: Optional[Batch] = None) -> None:
            nonlocal failed_count
            failed_count += 1
            records.append(
                {
                    "row_number": row_number,
                    "reg_no": reg_no,
                    "name": name,
                    "batch_id": batch.id if batch else None,
                    "batch_name": batch.name if batch else None,
                    "status": "failed",
                    "action": "none",
                    "reason": reason,
                }
            )

        if not reg_no:
            _fail("Missing registration number.")
            continue
        if len(reg_no) > 50 or not REG_NO_PATTERN.match(reg_no):
            _fail("Invalid registration number format.")
            continue
        if not name:
            _fail("Missing student name.")
            continue
        if len(name) > 120:
            _fail("Student name exceeds 120 characters.")
            continue
        if password and (len(password) < 6 or len(password) > 128):
            _fail("Password must be between 6 and 128 characters.")
            continue

        if reg_no in seen_reg_nos:
            _fail(f"Duplicate registration number in file (first seen at row {seen_reg_nos[reg_no]}).")
            continue
        seen_reg_nos[reg_no] = row_number

        batch, batch_err = _resolve_batch(db, row, default_batch, batches_by_id, batches_by_name)
        if batch_err is not None:
            _fail(batch_err)
            continue

        existing_user = db.query(User).filter(func.upper(User.reg_no) == reg_no).first()
        if existing_user is not None:
            if existing_user.role != "student":
                _fail(f"Registration number belongs to an existing {existing_user.role} account.", batch)
                continue

            if batch is None:
                skipped_count += 1
                records.append(
                    {
                        "row_number": row_number,
                        "reg_no": reg_no,
                        "name": name,
                        "batch_id": None,
                        "batch_name": None,
                        "status": "skipped",
                        "action": "none",
                        "reason": "Student account already exists.",
                    }
                )
                continue

            existing_enr = (
                db.query(StudentEnrollment)
                .filter(
                    StudentEnrollment.student_id == existing_user.id,
                    StudentEnrollment.batch_id == batch.id,
                )
                .first()
            )
            if existing_enr is not None:
                state_note = "already enrolled" if existing_enr.is_active else "already has an inactive enrollment"
                skipped_count += 1
                records.append(
                    {
                        "row_number": row_number,
                        "reg_no": reg_no,
                        "name": name,
                        "batch_id": batch.id,
                        "batch_name": batch.name,
                        "status": "skipped",
                        "action": "none",
                        "reason": f"Student already exists and {state_note} in batch '{batch.name}'.",
                    }
                )
                continue

            if commit:
                db.add(
                    StudentEnrollment(
                        student_id=existing_user.id,
                        batch_id=batch.id,
                        is_active=True,
                    )
                )
                enrolled_count += 1

            successful_count += 1
            records.append(
                {
                    "row_number": row_number,
                    "reg_no": reg_no,
                    "name": name,
                    "batch_id": batch.id,
                    "batch_name": batch.name,
                    "status": "successful",
                    "action": "enroll_existing",
                    "reason": (
                        f"Enrolled existing student in batch '{batch.name}'."
                        if commit
                        else f"Existing student will be enrolled in batch '{batch.name}'."
                    ),
                }
            )
            continue

        # New student account
        action = "create_and_enroll" if batch is not None else "create_student"
        if commit:
            new_user = User(
                name=name,
                reg_no=reg_no,
                password_hash=hash_password(password or DEFAULT_PASSWORD),
                role="student",
            )
            db.add(new_user)
            db.flush()
            created_users_count += 1
            if batch is not None:
                db.add(
                    StudentEnrollment(
                        student_id=new_user.id,
                        batch_id=batch.id,
                        is_active=True,
                    )
                )
                enrolled_count += 1

        successful_count += 1
        if batch is not None:
            reason = (
                f"Created student and enrolled in batch '{batch.name}'."
                if commit
                else f"Ready to create student and enroll in batch '{batch.name}'."
            )
        else:
            reason = "Created student account." if commit else "Ready to create student account."

        records.append(
            {
                "row_number": row_number,
                "reg_no": reg_no,
                "name": name,
                "batch_id": batch.id if batch else None,
                "batch_name": batch.name if batch else None,
                "status": "successful",
                "action": action,
                "reason": reason,
            }
        )

    if commit:
        db.commit()

    return {
        "filename": filename,
        "mode": "import" if commit else "preview",
        "total_rows": len(data_rows),
        "successful_count": successful_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "created_users_count": created_users_count,
        "enrolled_count": enrolled_count,
        "records": records,
    }
