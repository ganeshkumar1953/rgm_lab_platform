"""Rotate default student passwords to unique strong random passwords and save to backend/passwords.csv."""

from concurrent.futures import ThreadPoolExecutor
import csv
import os
from pathlib import Path
import secrets
from typing import Optional

from sqlalchemy.orm import Session

import auth_models  # noqa: F401 — ensure auth tables are registered on Base
from auth import hash_password, verify_password
from auth_security import validate_password_strength
from database import Base, SessionLocal, engine
from models import User

DEFAULT_PASSWORDS_CSV = Path(__file__).resolve().parent / "passwords.csv"
_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER = "abcdefghijkmnopqrstuvwxyz"
_DIGITS = "23456789"
_ALPHABET = _UPPER + _LOWER + _DIGITS


def _default_password_candidates() -> tuple[str, ...]:
    env_pw = os.getenv("STUDENT_DEFAULT_PASSWORD", "student123")
    return tuple(dict.fromkeys([env_pw, "student123", "testpass123"]))


def _generate_strong_password(
    reg_no: str,
    email: Optional[str],
    used: set[str],
) -> str:
    """Generate a unique 14-char human-typeable password satisfying validate_password_strength."""
    while True:
        chars = [secrets.choice(_ALPHABET) for _ in range(12)]
        # Guarantee uppercase, lowercase, and digit without starting with formula chars
        chars[0] = secrets.choice(_UPPER)
        chars[1] = secrets.choice(_LOWER)
        chars[2] = secrets.choice(_DIGITS)
        pw = f"{''.join(chars[0:4])}-{''.join(chars[4:8])}-{''.join(chars[8:12])}"
        if pw in used:
            continue
        try:
            validate_password_strength(pw, reg_no, email)
        except ValueError:
            continue
        used.add(pw)
        return pw


def _check_is_default(args: tuple[str, tuple[str, ...]]) -> bool:
    password_hash, candidates = args
    return any(verify_password(cand, password_hash) for cand in candidates)


def _load_existing_passwords(csv_path: Path) -> dict[str, dict[str, str]]:
    existing: dict[str, dict[str, str]] = {}
    if not csv_path.exists():
        return existing
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            reg_no = (row.get("reg_no") or "").strip().upper()
            password = row.get("password") or ""
            if reg_no and password:
                existing[reg_no] = {
                    "reg_no": reg_no,
                    "name": (row.get("name") or "").strip(),
                    "password": password,
                }
    return existing


def rotate_default_student_passwords(
    db: Session,
    output_csv: Path = DEFAULT_PASSWORDS_CSV,
    max_workers: int = 8,
) -> dict:
    """Replace any student's default password with a unique strong random password.

    Merges updated credentials into output_csv (reg_no,name,password) sorted by reg_no.
    """
    candidates = _default_password_candidates()
    students = (
        db.query(User)
        .filter(User.role == "student")
        .order_by(User.reg_no.asc())
        .all()
    )

    if students:
        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            is_default_flags = list(
                pool.map(
                    _check_is_default,
                    [(s.password_hash, candidates) for s in students],
                )
            )
    else:
        is_default_flags = []

    to_rotate = [s for s, flag in zip(students, is_default_flags) if flag]

    existing_rows = _load_existing_passwords(output_csv)
    used_passwords = {row["password"] for row in existing_rows.values()}

    new_passwords: list[str] = [
        _generate_strong_password(s.reg_no, s.email, used_passwords) for s in to_rotate
    ]

    if new_passwords:
        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            new_hashes = list(pool.map(hash_password, new_passwords))
    else:
        new_hashes = []

    for student, new_pw, new_hash in zip(to_rotate, new_passwords, new_hashes):
        student.password_hash = new_hash
        student.token_version = (student.token_version or 1) + 1
        existing_rows[student.reg_no.upper()] = {
            "reg_no": student.reg_no,
            "name": student.name,
            "password": new_pw,
        }

    if to_rotate:
        db.commit()

    if existing_rows or not output_csv.exists():
        output_csv.parent.mkdir(parents=True, exist_ok=True)
        with output_csv.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["reg_no", "name", "password"])
            writer.writeheader()
            for reg_key in sorted(existing_rows.keys()):
                writer.writerow(existing_rows[reg_key])

    return {
        "checked_count": len(students),
        "rotated_count": len(to_rotate),
        "skipped_count": len(students) - len(to_rotate),
        "output_csv": str(output_csv),
    }


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        summary = rotate_default_student_passwords(db)
    finally:
        db.close()
    print(
        f"Done: checked={summary['checked_count']}, "
        f"rotated={summary['rotated_count']}, "
        f"skipped={summary['skipped_count']}, "
        f"saved={summary['output_csv']}."
    )


if __name__ == "__main__":
    main()
