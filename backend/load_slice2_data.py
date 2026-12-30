"""Slice 2 data loader: clear test data (keep admin & experiments), import faculty.csv, load ML & CNS sections."""

import argparse
import csv
from pathlib import Path
import re
import secrets
import sys

from sqlalchemy import func
from sqlalchemy.orm import Session

import auth_models  # noqa: F401
from auth import hash_password
from auth_models import AuthCode, LoginLockout, RecoveryCode, RevokedToken, SecurityEvent
from database import Base, SessionLocal, engine
from models import (
    Batch,
    Dataset,
    Experiment,
    FacultyAssignment,
    Lab,
    StudentDraft,
    StudentEnrollment,
    Submission,
    SubmissionVersion,
    User,
)

BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_FACULTY_CSV = BACKEND_DIR / "faculty.csv"
DEFAULT_STUDENTS_CSV = BACKEND_DIR / "students.csv"
DEFAULT_ALLOC_CSV = BACKEND_DIR / "faculty_allocation.csv"

ACADEMIC_YEAR = "2026-27"
BRANCH = "CSE"
YEAR = "III"
SEMESTER = "II"

TARGET_LABS = {
    "Machine Learning": "ML",
    "Cryptography & Network Security": "CNS",
}

# Confirmed aliases between faculty_allocation.csv and faculty.csv
FACULTY_NAME_ALIASES = {
    "drnmadhusudhanareddy": "drnmadhusudhanreddy",
    "drnramanjaneyareddy": "drnramajaneyareddy",
    "mspsucharitha": "mrspuvvadasucharitha",
    "msstahseenbanu": "mrsstahseenbanu",
}


def _norm_name(raw: str) -> str:
    key = re.sub(r"[^a-z]+", "", (raw or "").lower())
    return FACULTY_NAME_ALIASES.get(key, key)


def validate_slice2_inputs(
    faculty_csv: Path = DEFAULT_FACULTY_CSV,
    students_csv: Path = DEFAULT_STUDENTS_CSV,
    alloc_csv: Path = DEFAULT_ALLOC_CSV,
) -> dict:
    """Validate CSV files and report any unmatched faculty or student names before writing."""
    for p in (faculty_csv, students_csv, alloc_csv):
        if not p.exists():
            raise FileNotFoundError(f"Required CSV not found: {p}")

    with faculty_csv.open("r", encoding="utf-8-sig", newline="") as f:
        faculty_rows = list(csv.DictReader(f))
    with students_csv.open("r", encoding="utf-8-sig", newline="") as f:
        student_rows = list(csv.DictReader(f))
    with alloc_csv.open("r", encoding="utf-8-sig", newline="") as f:
        alloc_rows = [
            r for r in csv.DictReader(f) if (r.get("subject") or "").strip() in TARGET_LABS
        ]

    fac_by_norm: dict[str, dict] = {}
    for row in faculty_rows:
        fac_by_norm[_norm_name(row["name"])] = row

    stu_by_reg: dict[str, dict] = {}
    for row in student_rows:
        reg = (row.get("reg_no") or "").strip().upper()
        name = (row.get("name") or "").strip()
        if reg and name:
            stu_by_reg[reg] = {"reg_no": reg, "name": name}

    unmatched_faculty: list[str] = []
    unmatched_students: list[str] = []
    section_keys: dict[tuple[str, str, str], dict] = {}

    for row in alloc_rows:
        subject = row["subject"].strip()
        group = row["group"].strip().upper()
        fac_raw = row["faculty"].strip()
        reg_no = row["reg_no"].strip().upper()

        fac_match = fac_by_norm.get(_norm_name(fac_raw))
        if fac_match is None and fac_raw not in unmatched_faculty:
            unmatched_faculty.append(fac_raw)

        if reg_no not in stu_by_reg and reg_no not in unmatched_students:
            unmatched_students.append(reg_no)

        key = (TARGET_LABS[subject], group, _norm_name(fac_raw))
        if key not in section_keys:
            section_keys[key] = {
                "lab_code": TARGET_LABS[subject],
                "subject": subject,
                "group": group,
                "faculty_raw": fac_raw,
                "faculty_email": fac_match["email"].strip().lower() if fac_match else None,
                "students": [],
            }
        section_keys[key]["students"].append(reg_no)

    return {
        "faculty_rows": faculty_rows,
        "student_rows": student_rows,
        "alloc_rows": alloc_rows,
        "sections": section_keys,
        "unmatched_faculty": sorted(unmatched_faculty),
        "unmatched_students": sorted(unmatched_students),
    }


def apply_slice2_reset_and_load(
    db: Session,
    faculty_csv: Path = DEFAULT_FACULTY_CSV,
    students_csv: Path = DEFAULT_STUDENTS_CSV,
    alloc_csv: Path = DEFAULT_ALLOC_CSV,
) -> dict:
    """Clear test users/submissions/old batches (keep admin & experiments) and load ML & CNS."""
    parsed = validate_slice2_inputs(faculty_csv, students_csv, alloc_csv)
    if parsed["unmatched_faculty"] or parsed["unmatched_students"]:
        raise ValueError(
            f"Unmatched records found: faculty={parsed['unmatched_faculty']}, "
            f"students={parsed['unmatched_students']}"
        )

    admin = db.query(User).filter(User.role == "admin").order_by(User.id.asc()).first()
    if admin is None:
        raise LookupError("No admin account found. Seed an admin before running Slice 2.")

    # Reassign kept experiments to admin and detach old lab/batch before clearing labs & batches
    db.query(Experiment).update(
        {
            Experiment.created_by: admin.id,
            Experiment.lab_id: None,
            Experiment.batch_id: None,
        }
    )

    # Clear test data while keeping admin and experiments
    for model_cls in (
        SubmissionVersion,
        Submission,
        StudentDraft,
        Dataset,
        FacultyAssignment,
        StudentEnrollment,
        Batch,
        Lab,
        AuthCode,
        RecoveryCode,
        RevokedToken,
        LoginLockout,
        SecurityEvent,
    ):
        db.query(model_cls).delete()

    db.query(User).filter(User.id != admin.id, User.role != "admin").delete()
    db.flush()

    # 1. Import faculty.csv with email login + temporary initial_password (forced change)
    fac_by_email: dict[str, User] = {}
    for idx, row in enumerate(parsed["faculty_rows"], start=1):
        email = row["email"].strip().lower()
        fac_user = User(
            name=row["name"].strip(),
            reg_no=f"FAC{idx:03d}",
            email=email,
            password_hash=hash_password(row["initial_password"].strip()),
            role="faculty",
            is_activated=True,
            must_change_password=True,
        )
        db.add(fac_user)
        fac_by_email[email] = fac_user
    db.flush()

    # 2. Create ML and CNS labs (Semester II)
    labs_by_code: dict[str, Lab] = {}
    for subject_name, lab_code in TARGET_LABS.items():
        lab = Lab(
            code=lab_code,
            name=subject_name,
            branch=BRANCH,
            year=YEAR,
            semester=SEMESTER,
            academic_year=ACADEMIC_YEAR,
            is_active=True,
        )
        db.add(lab)
        labs_by_code[lab_code] = lab
    db.flush()

    # 3. Create unactivated student accounts (remain unactivated until email OTC is added)
    placeholder_hash = hash_password(secrets.token_urlsafe(32))
    stu_by_reg: dict[str, User] = {}
    for srow in parsed["student_rows"]:
        reg = (srow.get("reg_no") or "").strip().upper()
        name = (srow.get("name") or "").strip()
        if not reg or not name or reg in stu_by_reg:
            continue
        stu = User(
            name=name,
            reg_no=reg,
            password_hash=placeholder_hash,
            role="student",
            is_activated=False,
            must_change_password=False,
        )
        db.add(stu)
        stu_by_reg[reg] = stu
    db.flush()

    # 4. Create sections per (lab, group, faculty), assign faculty, and enroll students (1 section/lab)
    group_counters: dict[tuple[str, str], int] = {}
    sections_created = 0
    assignments_created = 0
    enrollments_created = 0
    seen_stu_lab: set[tuple[int, int]] = set()

    for key in sorted(parsed["sections"].keys()):
        sec = parsed["sections"][key]
        lab = labs_by_code[sec["lab_code"]]
        fac = fac_by_email[sec["faculty_email"]]
        gc_key = (sec["lab_code"], sec["group"])
        group_counters[gc_key] = group_counters.get(gc_key, 0) + 1
        batch_name = f"{sec['lab_code']}-{sec['group']}-{group_counters[gc_key]}"

        batch = Batch(
            name=batch_name,
            branch=BRANCH,
            year=YEAR,
            semester=SEMESTER,
            academic_year=ACADEMIC_YEAR,
            is_active=True,
        )
        db.add(batch)
        db.flush()
        sections_created += 1

        db.add(
            FacultyAssignment(
                faculty_id=fac.id,
                lab_id=lab.id,
                batch_id=batch.id,
                is_active=True,
            )
        )
        assignments_created += 1

        for reg in sec["students"]:
            stu = stu_by_reg[reg]
            sl_key = (stu.id, lab.id)
            if sl_key in seen_stu_lab:
                raise ValueError(
                    f"Student {reg} appears in multiple sections of {sec['lab_code']}."
                )
            seen_stu_lab.add(sl_key)
            db.add(
                StudentEnrollment(
                    student_id=stu.id,
                    batch_id=batch.id,
                    is_active=True,
                )
            )
            enrollments_created += 1

    # 5. Share existing ML experiments across all ML sections (lab_id=ML.id, batch_id=None)
    ml_lab = labs_by_code["ML"]
    exps = db.query(Experiment).all()
    for exp in exps:
        exp.lab_id = ml_lab.id
        exp.batch_id = None

    db.commit()
    return {
        "faculty_imported": len(fac_by_email),
        "students_imported": len(stu_by_reg),
        "labs_created": len(labs_by_code),
        "sections_created": sections_created,
        "assignments_created": assignments_created,
        "enrollments_created": enrollments_created,
        "experiments_shared": len(exps),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Slice 2 reset and ML/CNS loader.")
    parser.add_argument("--dry-run", action="store_true", help="Validate CSVs and report unmatched names only.")
    parser.add_argument("--apply", action="store_true", help="Apply reset and load to the database.")
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        parser.error("Specify --dry-run or --apply.")

    parsed = validate_slice2_inputs()
    print(f"ML/CNS allocation rows: {len(parsed['alloc_rows'])}")
    print(f"Sections detected: {len(parsed['sections'])}")
    print(f"Unmatched faculty: {parsed['unmatched_faculty']}")
    print(f"Unmatched students: {parsed['unmatched_students']}")

    if parsed["unmatched_faculty"] or parsed["unmatched_students"]:
        return 1

    if args.dry_run:
        print("Dry-run passed with 0 unmatched names.")
        return 0

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        summary = apply_slice2_reset_and_load(db)
    finally:
        db.close()

    print("Slice 2 applied:", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
