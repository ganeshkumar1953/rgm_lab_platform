"""Secure dataset validation, storage, preview, and Docker mount helpers."""

import csv
import hashlib
import io
import json
import os
import re
import uuid
import zipfile
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook

DEFAULT_DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
MAX_DATASET_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ZIP_ENTRIES = 500
MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB
ALLOWED_DATASET_EXTENSIONS = {".csv", ".xlsx", ".json", ".zip"}
SAFE_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
PREVIEW_ROW_LIMIT = 20

CONTENT_TYPES = {
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".zip": "application/zip",
}


def get_datasets_dir() -> Path:
    """Return the configured dataset storage directory, creating it if needed."""
    raw = os.getenv("DATASETS_DIR", "").strip()
    root = Path(raw) if raw else DEFAULT_DATASETS_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def sanitize_filename(raw_name: str) -> str:
    """Strip directory paths and unsafe characters from an uploaded filename."""
    if not raw_name or "\x00" in raw_name:
        raise ValueError("Invalid filename.")
    # Handle both Windows and POSIX separators regardless of host OS
    leaf = raw_name.replace("\\", "/").split("/")[-1].strip()
    if not leaf or leaf in (".", ".."):
        raise ValueError("Invalid filename.")
    cleaned = SAFE_FILENAME_CHARS_RE.sub("_", leaf).strip("._")
    if not cleaned:
        raise ValueError("Invalid filename.")
    if len(cleaned) > 120:
        stem = Path(cleaned).stem[:100]
        ext = Path(cleaned).suffix[:15]
        cleaned = f"{stem}{ext}"
    return cleaned


def _validate_zip_entry_name(name: str) -> None:
    """Reject path traversal, absolute paths, drive letters, and null bytes in ZIP entries."""
    if not name or "\x00" in name:
        raise ValueError("ZIP archive contains an invalid entry name.")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise ValueError(f"ZIP archive contains an unsafe absolute path: {name}")
    parts = [p for p in normalized.split("/") if p]
    if ".." in parts:
        raise ValueError(f"ZIP archive contains a path-traversal entry: {name}")


def validate_dataset_content(filename: str, content: bytes) -> tuple[str, str, str]:
    """Validate extension, size, and file contents.

    Returns (safe_filename, file_ext, content_type). Raises ValueError if invalid.
    """
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_DATASET_EXTENSIONS:
        raise ValueError(
            "Unsupported dataset format. Allowed types: .csv, .xlsx, .json, .zip."
        )
    if not content:
        raise ValueError("Uploaded dataset file is empty.")
    if len(content) > MAX_DATASET_BYTES:
        raise ValueError("Dataset file exceeds the 10 MB size limit.")

    if ext == ".csv":
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV dataset must be UTF-8 encoded.") from exc
        rows = list(csv.reader(io.StringIO(text, newline="")))
        if not rows or not any(cell.strip() for cell in rows[0]):
            raise ValueError("CSV dataset must include a non-empty header row.")

    elif ext == ".xlsx":
        wb = None
        try:
            wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            if not wb.sheetnames:
                raise ValueError("XLSX dataset contains no worksheets.")
            ws = wb.active
            first_row = next(ws.iter_rows(values_only=True), None)
            if first_row is None or not any(v is not None and str(v).strip() for v in first_row):
                raise ValueError("XLSX dataset active worksheet is empty.")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Invalid XLSX dataset: {exc}") from exc
        finally:
            if wb is not None:
                wb.close()

    elif ext == ".json":
        try:
            text = content.decode("utf-8-sig")
            json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON dataset: {exc}") from exc

    elif ext == ".zip":
        try:
            with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
                infos = zf.infolist()
                if not infos:
                    raise ValueError("ZIP dataset archive is empty.")
                if len(infos) > MAX_ZIP_ENTRIES:
                    raise ValueError(
                        f"ZIP archive exceeds the maximum of {MAX_ZIP_ENTRIES} entries."
                    )
                total_uncompressed = 0
                for info in infos:
                    _validate_zip_entry_name(info.filename)
                    # Reject symlinks (POSIX mode S_IFLNK = 0o120000)
                    if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                        raise ValueError(
                            f"ZIP archive contains a symbolic link entry: {info.filename}"
                        )
                    total_uncompressed += max(0, info.file_size)
                    if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                        raise ValueError(
                            "ZIP archive uncompressed size exceeds the 50 MB limit."
                        )
                bad_member = zf.testzip()
                if bad_member is not None:
                    raise ValueError(f"Corrupt ZIP entry: {bad_member}")
        except zipfile.BadZipFile as exc:
            raise ValueError("Uploaded file is not a valid ZIP archive.") from exc

    return safe_name, ext, CONTENT_TYPES[ext]


def save_dataset_bytes(owner_id: int, file_ext: str, content: bytes) -> tuple[str, str]:
    """Persist validated dataset bytes under a randomized filename.

    Returns (stored_rel_path, sha256_hex).
    """
    root = get_datasets_dir().resolve()
    owner_subdir = f"u_{owner_id}"
    target_dir = (root / owner_subdir).resolve()
    if root not in target_dir.parents and target_dir != root:
        raise ValueError("Invalid storage path.")
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid.uuid4().hex}{file_ext}"
    dest = (target_dir / stored_name).resolve()
    if dest.parent != target_dir:
        raise ValueError("Invalid storage path.")
    dest.write_bytes(content)
    dest.chmod(0o644)

    digest = hashlib.sha256(content).hexdigest()
    return f"{owner_subdir}/{stored_name}", digest


def resolve_dataset_path(stored_rel_path: str) -> Path:
    """Resolve a stored relative path safely inside DATASETS_DIR."""
    root = get_datasets_dir().resolve()
    candidate = (root / stored_rel_path).resolve()
    if root not in candidate.parents:
        raise ValueError("Unsafe dataset storage path.")
    return candidate


def delete_dataset_file(stored_rel_path: str) -> None:
    """Remove a dataset file from disk if it exists."""
    path = resolve_dataset_path(stored_rel_path)
    if path.exists() and path.is_file():
        path.unlink()


def get_dataset_mount_spec(stored_rel_path: str, original_filename: str) -> tuple[Path, str]:
    """Return (host_path, container_mount_arg) for read-only Docker execution mounts."""
    host_path = resolve_dataset_path(stored_rel_path)
    safe_name = sanitize_filename(original_filename)
    return host_path, f"{host_path}:/datasets/{safe_name}:ro"


def build_dataset_preview(stored_rel_path: str, file_ext: str) -> dict:
    """Generate a bounded preview for CSV, XLSX, JSON, or ZIP datasets."""
    path = resolve_dataset_path(stored_rel_path)
    if not path.exists():
        raise FileNotFoundError("Dataset file is missing from storage.")

    if file_ext == ".csv":
        text = path.read_text(encoding="utf-8-sig")
        rows = list(csv.reader(io.StringIO(text, newline="")))
        headers = rows[0] if rows else []
        data_rows = rows[1:]
        return {
            "format": "csv",
            "headers": headers,
            "rows": data_rows[:PREVIEW_ROW_LIMIT],
            "total_rows": len(data_rows),
            "truncated": len(data_rows) > PREVIEW_ROW_LIMIT,
        }

    if file_ext == ".xlsx":
        wb = None
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
            ws = wb.active
            all_rows = [
                ["" if v is None else str(v) for v in row]
                for row in ws.iter_rows(values_only=True)
            ]
            headers = all_rows[0] if all_rows else []
            data_rows = all_rows[1:]
            return {
                "format": "xlsx",
                "sheet_names": list(wb.sheetnames),
                "headers": headers,
                "rows": data_rows[:PREVIEW_ROW_LIMIT],
                "total_rows": len(data_rows),
                "truncated": len(data_rows) > PREVIEW_ROW_LIMIT,
            }
        finally:
            if wb is not None:
                wb.close()

    if file_ext == ".json":
        parsed = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(parsed, list):
            sample = parsed[:PREVIEW_ROW_LIMIT]
            total = len(parsed)
            truncated = total > PREVIEW_ROW_LIMIT
        elif isinstance(parsed, dict):
            keys = list(parsed.keys())[:PREVIEW_ROW_LIMIT]
            sample = {k: parsed[k] for k in keys}
            total = len(parsed)
            truncated = total > PREVIEW_ROW_LIMIT
        else:
            sample = parsed
            total = 1
            truncated = False
        return {
            "format": "json",
            "json_type": type(parsed).__name__,
            "total_items": total,
            "sample": sample,
            "truncated": truncated,
        }

    if file_ext == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            entries = [
                {
                    "filename": info.filename,
                    "file_size": info.file_size,
                    "compress_size": info.compress_size,
                    "is_dir": info.is_dir(),
                }
                for info in infos[:100]
            ]
            return {
                "format": "zip",
                "total_entries": len(infos),
                "entries": entries,
                "truncated": len(infos) > 100,
            }

    raise ValueError(f"Unsupported preview format: {file_ext}")
