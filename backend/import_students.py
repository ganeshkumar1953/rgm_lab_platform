"""Create student accounts from backend/students.csv (columns: reg_no,name[,password])."""

import csv
import os
from pathlib import Path

from auth import hash_password
from database import Base, SessionLocal, engine
from models import User

CSV_PATH = Path(__file__).resolve().parent / "students.csv"
DEFAULT_PASSWORD = os.getenv("STUDENT_DEFAULT_PASSWORD", "student123")


def import_students(csv_path: Path = CSV_PATH) -> tuple[int, int]:
    """Idempotently import student accounts from a CSV file with reg_no,name columns."""
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    created = 0
    skipped = 0
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {"reg_no", "name"}.issubset(
                {f.strip() for f in reader.fieldnames if f}
            ):
                raise ValueError("CSV must have header columns: reg_no,name")

            for row in reader:
                reg_no = (row.get("reg_no") or "").strip()
                name = (row.get("name") or "").strip()
                if not reg_no or not name:
                    continue

                existing = db.query(User).filter(User.reg_no == reg_no).first()
                if existing is not None:
                    skipped += 1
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
        db.close()

    return created, skipped


if __name__ == "__main__":
    created, skipped = import_students()
    print(f"Done: created {created}, skipped {skipped} existing students from {CSV_PATH.name}.")
