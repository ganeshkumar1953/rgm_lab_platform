"""Create or sync student names from backend/students.csv (columns: reg_no,name[,password])."""

import csv
import os
from pathlib import Path
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

import auth_models  # noqa: F401 — ensure auth tables are registered on Base
from auth import hash_password
from database import Base, SessionLocal, engine
from models import User

CSV_PATH = Path(__file__).resolve().parent / "students.csv"
DEFAULT_PASSWORD = os.getenv("STUDENT_DEFAULT_PASSWORD", "student123")


def import_students(
    csv_path: Path = CSV_PATH,
    db: Optional[Session] = None,
) -> tuple[int, int, int]:
    """Import missing students and update mismatched student names from CSV.

    Only updates `name` on existing student rows; keeps passwords, submissions,
    and enrollments untouched. Returns (created, names_updated, unchanged).
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    owns_session = db is None
    if owns_session:
        Base.metadata.create_all(bind=engine)
        db = SessionLocal()

    created = 0
    names_updated = 0
    unchanged = 0
    try:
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

                existing = (
                    db.query(User)
                    .filter(func.lower(User.reg_no) == reg_no.lower())
                    .first()
                )
                if existing is not None:
                    if existing.role == "student" and existing.name != name:
                        existing.name = name
                        names_updated += 1
                    else:
                        unchanged += 1
                    continue

                password = (row.get("password") or "").strip() or DEFAULT_PASSWORD
                db.add(
                    User(
                        name=name,
                        reg_no=reg_no,
                        password_hash=hash_password(password),
                        role="student",
                    )
                )
                created += 1
        db.commit()
    finally:
        if owns_session:
            db.close()

    return created, names_updated, unchanged


if __name__ == "__main__":
    created, names_updated, unchanged = import_students()
    print(
        f"Done: created {created}, updated {names_updated} name(s), "
        f"unchanged {unchanged} from {CSV_PATH.name}."
    )
