"""Faculty allocation PDF text extraction, matching, and preview logic."""

import io
import re
from pathlib import Path
from typing import Optional

import pypdfium2 as pdfium
from sqlalchemy.orm import Session

from models import Batch, FacultyAssignment, Lab, StudentEnrollment, User

MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB
# Matches registration numbers like 24091A0501, 24091A0579, 23091A05A1, etc. (must contain digits)
REG_NO_TOKEN_RE = re.compile(r"\b([A-Z0-9][A-Z0-9_-]{4,})\b", re.IGNORECASE)
FACULTY_HEADER_RE = re.compile(
    r"^\s*(?:faculty|guide|mentor|instructor|supervisor)(?:\s+name|\s+id)?\s*[:\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)


def extract_pdf_pages_text(filename: str, content: bytes) -> list[tuple[int, str]]:
    """Extract selectable text per page from a PDF using pypdfium2.

    Returns list of (page_number_1_indexed, text). Raises ValueError for invalid PDFs.
    """
    ext = Path(filename or "").suffix.lower()
    if ext != ".pdf":
        raise ValueError("Unsupported file type. Upload a .pdf file.")
    if not content:
        raise ValueError("Uploaded PDF file is empty.")
    if len(content) > MAX_PDF_BYTES:
        raise ValueError("Uploaded PDF exceeds the 10 MB limit.")
    if not content.startswith(b"%PDF"):
        raise ValueError("Uploaded file is not a valid PDF document.")

    doc = None
    pages: list[tuple[int, str]] = []
    try:
        doc = pdfium.PdfDocument(io.BytesIO(content))
        for page_index in range(len(doc)):
            page = doc[page_index]
            textpage = page.get_textpage()
            try:
                text = textpage.get_text_range() or ""
            finally:
                textpage.close()
            pages.append((page_index + 1, text))
    except Exception as exc:
        raise ValueError(f"Failed to read PDF file: {exc}") from exc
    finally:
        if doc is not None:
            doc.close()

    return pages


def _find_faculty_matches(
    text: str,
    faculty_by_reg: dict[str, User],
    faculty_users: list[User],
) -> list[User]:
    """Match faculty accounts referenced by reg_no or full name inside a text snippet."""
    # 1. Exact reg_no token matches (case-insensitive)
    reg_hits: dict[int, User] = {}
    for match in REG_NO_TOKEN_RE.finditer(text):
        token = match.group(1).upper()
        if token in faculty_by_reg:
            user = faculty_by_reg[token]
            reg_hits[user.id] = user
    if reg_hits:
        return list(reg_hits.values())

    # 2. Substring match against existing faculty names (case-insensitive)
    lowered = " ".join(text.lower().split())
    name_hits: dict[int, User] = {}
    for fac in faculty_users:
        fac_name = " ".join(fac.name.lower().split())
        if fac_name and fac_name in lowered:
            name_hits[fac.id] = fac
    return list(name_hits.values())


def _extract_student_tokens(text: str, exclude_regs: set[str]) -> list[str]:
    """Extract likely student registration number tokens from a line."""
    tokens: list[str] = []
    seen: set[str] = set()
    for match in REG_NO_TOKEN_RE.finditer(text):
        tok = match.group(1).upper()
        if tok in exclude_regs or tok in seen:
            continue
        # Require at least 2 digits to avoid matching plain words like "FACULTY" or "BATCH"
        digit_count = sum(ch.isdigit() for ch in tok)
        if digit_count >= 2:
            seen.add(tok)
            tokens.append(tok)
    return tokens


def preview_allocation_pdf(
    db: Session,
    filename: str,
    content: bytes,
    lab_id: int,
    batch_id: int,
) -> dict:
    """Parse a faculty allocation PDF and return a preview without modifying the DB."""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise LookupError(f"Lab ID {lab_id} not found.")
    if not lab.is_active:
        raise ValueError(f"Lab '{lab.code}' is inactive.")

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise LookupError(f"Batch ID {batch_id} not found.")
    if not batch.is_active:
        raise ValueError(f"Batch '{batch.name}' is inactive.")

    pages = extract_pdf_pages_text(filename, content)
    total_text_len = sum(len(t.strip()) for _, t in pages)
    warnings: list[str] = []
    if total_text_len == 0:
        warnings.append(
            "No selectable text was found in this PDF. Scanned/image-only PDFs require OCR and are not supported."
        )

    students_by_reg: dict[str, User] = {
        u.reg_no.strip().upper(): u
        for u in db.query(User).filter(User.role == "student").all()
    }
    faculty_users: list[User] = db.query(User).filter(User.role == "faculty").all()
    faculty_by_reg: dict[str, User] = {
        u.reg_no.strip().upper(): u for u in faculty_users
    }
    existing_enrolled_ids: set[int] = {
        e.student_id
        for e in db.query(StudentEnrollment)
        .filter(StudentEnrollment.batch_id == batch.id)
        .all()
    }
    existing_assigned_fac_ids: set[int] = {
        a.faculty_id
        for a in db.query(FacultyAssignment)
        .filter(
            FacultyAssignment.lab_id == lab.id,
            FacultyAssignment.batch_id == batch.id,
        )
        .all()
    }

    records: list[dict] = []
    counts = {"valid": 0, "unmatched": 0, "duplicate": 0, "ambiguous": 0}
    seen_pairs: set[tuple[str, Optional[int]]] = set()
    student_to_faculty: dict[str, set[int]] = {}

    current_faculty_ref: Optional[str] = None
    current_faculty_matches: list[User] = []
    row_number = 0

    for page_num, text in pages:
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue

            # Check if line declares a faculty section header (e.g. "Faculty: FAC001" or "Faculty: Dr. A")
            header_match = FACULTY_HEADER_RE.match(line)
            if header_match:
                ref_text = header_match.group(1).strip()
                current_faculty_ref = ref_text
                current_faculty_matches = _find_faculty_matches(
                    ref_text, faculty_by_reg, faculty_users
                )
                continue

            line_fac_matches = _find_faculty_matches(line, faculty_by_reg, faculty_users)
            exclude_regs = {f.reg_no.strip().upper() for f in line_fac_matches}
            exclude_regs.update(faculty_by_reg.keys())
            student_tokens = _extract_student_tokens(line, exclude_regs)

            # Standalone faculty name/ID line (no student reg_no on the same line)
            if not student_tokens and line_fac_matches:
                current_faculty_ref = line
                current_faculty_matches = line_fac_matches
                continue

            if not student_tokens:
                continue

            if line_fac_matches:
                fac_matches = line_fac_matches
                fac_ref = ", ".join(f.reg_no for f in line_fac_matches)
            else:
                fac_matches = current_faculty_matches
                fac_ref = current_faculty_ref or ""

            for stu_reg in student_tokens:
                row_number += 1
                student = students_by_reg.get(stu_reg)

                # Ambiguous: multiple faculty matched the line/header
                if len(fac_matches) > 1:
                    counts["ambiguous"] += 1
                    names = ", ".join(f"{f.name} ({f.reg_no})" for f in fac_matches)
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": student.id if student else None,
                            "student_name": student.name if student else None,
                            "faculty_ref": fac_ref,
                            "faculty_id": None,
                            "faculty_reg_no": None,
                            "faculty_name": None,
                            "status": "ambiguous",
                            "reason": f"Multiple faculty accounts matched: {names}.",
                        }
                    )
                    continue

                fac = fac_matches[0] if len(fac_matches) == 1 else None

                # Unmatched: student or faculty not found in database
                if student is None and fac is None:
                    counts["unmatched"] += 1
                    reason = (
                        f"Student '{stu_reg}' not found and faculty '{fac_ref}' not matched."
                        if fac_ref
                        else f"Student '{stu_reg}' not found and no faculty header/reference found."
                    )
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": None,
                            "student_name": None,
                            "faculty_ref": fac_ref,
                            "faculty_id": None,
                            "faculty_reg_no": None,
                            "faculty_name": None,
                            "status": "unmatched",
                            "reason": reason,
                        }
                    )
                    continue

                if student is None:
                    counts["unmatched"] += 1
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": None,
                            "student_name": None,
                            "faculty_ref": fac_ref,
                            "faculty_id": fac.id,
                            "faculty_reg_no": fac.reg_no,
                            "faculty_name": fac.name,
                            "status": "unmatched",
                            "reason": f"Student registration number '{stu_reg}' not found.",
                        }
                    )
                    continue

                if fac is None:
                    counts["unmatched"] += 1
                    reason = (
                        f"Faculty '{fac_ref}' could not be matched to an existing faculty account."
                        if fac_ref
                        else "No faculty reference found for this student."
                    )
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": student.id,
                            "student_name": student.name,
                            "faculty_ref": fac_ref,
                            "faculty_id": None,
                            "faculty_reg_no": None,
                            "faculty_name": None,
                            "status": "unmatched",
                            "reason": reason,
                        }
                    )
                    continue

                # Duplicate pair in the same PDF
                pair_key = (stu_reg, fac.id)
                if pair_key in seen_pairs:
                    counts["duplicate"] += 1
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": student.id,
                            "student_name": student.name,
                            "faculty_ref": fac_ref,
                            "faculty_id": fac.id,
                            "faculty_reg_no": fac.reg_no,
                            "faculty_name": fac.name,
                            "status": "duplicate",
                            "reason": f"Duplicate mapping for {stu_reg} -> {fac.reg_no} in uploaded PDF.",
                        }
                    )
                    continue
                seen_pairs.add(pair_key)

                # Ambiguous: same student mapped to more than one distinct faculty in the PDF
                prev_facs = student_to_faculty.setdefault(stu_reg, set())
                if prev_facs and fac.id not in prev_facs:
                    prev_facs.add(fac.id)
                    counts["ambiguous"] += 1
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": student.id,
                            "student_name": student.name,
                            "faculty_ref": fac_ref,
                            "faculty_id": fac.id,
                            "faculty_reg_no": fac.reg_no,
                            "faculty_name": fac.name,
                            "status": "ambiguous",
                            "reason": f"Student '{stu_reg}' is mapped to multiple faculty accounts in this PDF.",
                        }
                    )
                    continue
                prev_facs.add(fac.id)

                # Already completely applied in DB
                already_enrolled = student.id in existing_enrolled_ids
                already_assigned = fac.id in existing_assigned_fac_ids
                if already_enrolled and already_assigned:
                    counts["duplicate"] += 1
                    records.append(
                        {
                            "row_number": row_number,
                            "page_number": page_num,
                            "raw_line": line[:200],
                            "student_reg_no": stu_reg,
                            "student_id": student.id,
                            "student_name": student.name,
                            "faculty_ref": fac_ref,
                            "faculty_id": fac.id,
                            "faculty_reg_no": fac.reg_no,
                            "faculty_name": fac.name,
                            "status": "duplicate",
                            "reason": (
                                f"Student already enrolled in '{batch.name}' and faculty "
                                f"'{fac.reg_no}' already assigned to '{lab.code}' / '{batch.name}'."
                            ),
                        }
                    )
                    continue

                # Valid mapping ready for admin confirmation
                counts["valid"] += 1
                actions = []
                if not already_assigned:
                    actions.append(f"assign {fac.reg_no}")
                if not already_enrolled:
                    actions.append(f"enroll {stu_reg}")
                records.append(
                    {
                        "row_number": row_number,
                        "page_number": page_num,
                        "raw_line": line[:200],
                        "student_reg_no": stu_reg,
                        "student_id": student.id,
                        "student_name": student.name,
                        "faculty_ref": fac_ref,
                        "faculty_id": fac.id,
                        "faculty_reg_no": fac.reg_no,
                        "faculty_name": fac.name,
                        "status": "valid",
                        "reason": f"Ready to {' and '.join(actions)} in '{lab.code}' / '{batch.name}'.",
                    }
                )

    return {
        "filename": filename,
        "lab_id": lab.id,
        "lab_code": lab.code,
        "batch_id": batch.id,
        "batch_name": batch.name,
        "pages_scanned": len(pages),
        "extracted_text_length": total_text_len,
        "total_records": len(records),
        "valid_count": counts["valid"],
        "unmatched_count": counts["unmatched"],
        "duplicate_count": counts["duplicate"],
        "ambiguous_count": counts["ambiguous"],
        "warnings": warnings,
        "records": records,
    }


def apply_allocation_mappings(
    db: Session,
    lab_id: int,
    batch_id: int,
    mappings: list[tuple[int, int]],
) -> dict:
    """Apply confirmed (student_id, faculty_id) mappings idempotently.

    Preserves existing assignments and enrollments (active or inactive).
    """
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise LookupError(f"Lab ID {lab_id} not found.")
    if not lab.is_active:
        raise ValueError(f"Lab '{lab.code}' is inactive.")

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise LookupError(f"Batch ID {batch_id} not found.")
    if not batch.is_active:
        raise ValueError(f"Batch '{batch.name}' is inactive.")

    assignments_created = 0
    assignments_skipped = 0
    enrollments_created = 0
    enrollments_skipped = 0
    failed_count = 0
    results: list[dict] = []

    seen_assign_facs: set[int] = set()
    seen_enroll_stus: set[int] = set()

    for student_id, faculty_id in mappings:
        student = db.query(User).filter(User.id == student_id).first()
        faculty = db.query(User).filter(User.id == faculty_id).first()

        if student is None or student.role != "student":
            failed_count += 1
            results.append(
                {
                    "student_id": student_id,
                    "faculty_id": faculty_id,
                    "status": "failed",
                    "reason": f"User ID {student_id} is not an existing student account.",
                }
            )
            continue

        if faculty is None or faculty.role != "faculty":
            failed_count += 1
            results.append(
                {
                    "student_id": student_id,
                    "faculty_id": faculty_id,
                    "status": "failed",
                    "reason": f"User ID {faculty_id} is not an existing faculty account.",
                }
            )
            continue

        notes: list[str] = []

        # Faculty assignment (unique per faculty_id, lab_id, batch_id)
        if faculty.id not in seen_assign_facs:
            seen_assign_facs.add(faculty.id)
            existing_a = (
                db.query(FacultyAssignment)
                .filter(
                    FacultyAssignment.faculty_id == faculty.id,
                    FacultyAssignment.lab_id == lab.id,
                    FacultyAssignment.batch_id == batch.id,
                )
                .first()
            )
            if existing_a is None:
                db.add(
                    FacultyAssignment(
                        faculty_id=faculty.id,
                        lab_id=lab.id,
                        batch_id=batch.id,
                        is_active=True,
                    )
                )
                assignments_created += 1
                notes.append(f"Assigned faculty {faculty.reg_no}")
            else:
                assignments_skipped += 1
                notes.append(f"Faculty {faculty.reg_no} assignment already existed (preserved)")

        # Student enrollment (unique per student_id, batch_id)
        if student.id not in seen_enroll_stus:
            seen_enroll_stus.add(student.id)
            existing_e = (
                db.query(StudentEnrollment)
                .filter(
                    StudentEnrollment.student_id == student.id,
                    StudentEnrollment.batch_id == batch.id,
                )
                .first()
            )
            if existing_e is None:
                db.add(
                    StudentEnrollment(
                        student_id=student.id,
                        batch_id=batch.id,
                        is_active=True,
                    )
                )
                enrollments_created += 1
                notes.append(f"Enrolled student {student.reg_no}")
            else:
                enrollments_skipped += 1
                notes.append(f"Student {student.reg_no} enrollment already existed (preserved)")

        results.append(
            {
                "student_id": student.id,
                "faculty_id": faculty.id,
                "status": "applied" if any(n.startswith(("Assigned", "Enrolled")) for n in notes) else "skipped",
                "reason": "; ".join(notes) if notes else "Already processed in this request.",
            }
        )

    db.commit()
    return {
        "lab_id": lab.id,
        "batch_id": batch.id,
        "assignments_created": assignments_created,
        "assignments_skipped": assignments_skipped,
        "enrollments_created": enrollments_created,
        "enrollments_skipped": enrollments_skipped,
        "failed_count": failed_count,
        "records": results,
    }
