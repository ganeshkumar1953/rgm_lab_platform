"""Idempotently place students.csv students, FAC001, and unscoped experiments into one lab and batch."""

import csv
import os
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

import auth_models  # noqa: F401 — ensure auth tables are registered on Base
from auth import hash_password
from database import Base, SessionLocal, engine
from models import Batch, Experiment, FacultyAssignment, Lab, StudentEnrollment, User
from record_config import ACADEMIC_YEAR, BRANCH, LAB_NAME, SEMESTER, YEAR

DEFAULT_CSV_PATH = Path(__file__).resolve().parent / "students.csv"
DEFAULT_PASSWORD = os.getenv("STUDENT_DEFAULT_PASSWORD", "student123")
DEFAULT_LAB_CODE = "CS301"
DEFAULT_BATCH_NAME = "CSE-III"


def setup_default_batch(
    db: Session,
    csv_path: Path = DEFAULT_CSV_PATH,
    faculty_reg_no: str = "FAC001",
    lab_code: str = DEFAULT_LAB_CODE,
    batch_name: str = DEFAULT_BATCH_NAME,
) -> dict:
    """Create/reuse one active lab and batch, assign faculty, enroll CSV students, and scope experiments."""
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    code = lab_code.strip().upper()
    lab = db.query(Lab).filter(func.upper(Lab.code) == code).first()
    if lab is None:
        lab = Lab(
            code=code,
            name=LAB_NAME,
            branch=BRANCH,
            year=YEAR,
            semester=SEMESTER,
            academic_year=ACADEMIC_YEAR,
            is_active=True,
        )
        db.add(lab)
        db.flush()
    elif not lab.is_active:
        lab.is_active = True

    bname = batch_name.strip()
    batch = (
        db.query(Batch)
        .filter(Batch.name == bname, Batch.academic_year == ACADEMIC_YEAR)
        .first()
    )
    if batch is None:
        batch = Batch(
            name=bname,
            branch=BRANCH,
            year=YEAR,
            semester=SEMESTER,
            academic_year=ACADEMIC_YEAR,
            is_active=True,
        )
        db.add(batch)
        db.flush()
    elif not batch.is_active:
        batch.is_active = True

    faculty = (
        db.query(User)
        .filter(
            func.lower(User.reg_no) == faculty_reg_no.strip().lower(),
            User.role == "faculty",
        )
        .first()
    )
    if faculty is None:
        raise LookupError(f"Faculty account '{faculty_reg_no}' not found.")

    assignment = (
        db.query(FacultyAssignment)
        .filter(
            FacultyAssignment.faculty_id == faculty.id,
            FacultyAssignment.lab_id == lab.id,
            FacultyAssignment.batch_id == batch.id,
        )
        .first()
    )
    if assignment is None:
        db.add(
            FacultyAssignment(
                faculty_id=faculty.id,
                lab_id=lab.id,
                batch_id=batch.id,
                is_active=True,
            )
        )
    elif not assignment.is_active:
        assignment.is_active = True

    students_created = 0
    enrollments_created = 0
    enrollments_existing = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"reg_no", "name"}.issubset(
            {f.strip() for f in reader.fieldnames if f}
        ):
            raise ValueError("CSV must have header columns: reg_no,name")

        for row in reader:
            reg_no = (row.get("reg_no") or "").strip().upper()
            name = (row.get("name") or "").strip()
            if not reg_no or not name:
                continue

            user = (
                db.query(User)
                .filter(func.lower(User.reg_no) == reg_no.lower())
                .first()
            )
            if user is None:
                password = (row.get("password") or "").strip() or DEFAULT_PASSWORD
                user = User(
                    name=name,
                    reg_no=reg_no,
                    password_hash=hash_password(password),
                    role="student",
                )
                db.add(user)
                db.flush()
                students_created += 1

            if user.role != "student":
                continue

            if user.name != name:
                user.name = name

            enrollment = (
                db.query(StudentEnrollment)
                .filter(
                    StudentEnrollment.student_id == user.id,
                    StudentEnrollment.batch_id == batch.id,
                )
                .first()
            )
            if enrollment is None:
                db.add(
                    StudentEnrollment(
                        student_id=user.id,
                        batch_id=batch.id,
                        is_active=True,
                    )
                )
                enrollments_created += 1
            else:
                if not enrollment.is_active:
                    enrollment.is_active = True
                enrollments_existing += 1

    unscoped_exps = (
        db.query(Experiment)
        .filter(Experiment.lab_id.is_(None) | Experiment.batch_id.is_(None))
        .all()
    )
    for exp in unscoped_exps:
        exp.lab_id = lab.id
        exp.batch_id = batch.id

    db.commit()
    return {
        "lab_id": lab.id,
        "lab_code": lab.code,
        "batch_id": batch.id,
        "batch_name": batch.name,
        "students_created": students_created,
        "enrollments_created": enrollments_created,
        "enrollments_existing": enrollments_existing,
        "experiments_scoped": len(unscoped_exps),
    }


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        summary = setup_default_batch(db)
    finally:
        db.close()
    print(
        f"Done: lab={summary['lab_code']} (id={summary['lab_id']}), "
        f"batch={summary['batch_name']} (id={summary['batch_id']}), "
        f"students_created={summary['students_created']}, "
        f"enrollments_created={summary['enrollments_created']}, "
        f"enrollments_existing={summary['enrollments_existing']}, "
        f"experiments_scoped={summary['experiments_scoped']}."
    )


if __name__ == "__main__":
    main()
