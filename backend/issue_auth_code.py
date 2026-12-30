r"""Admin CLI script to issue single-use expiring activation or password-reset codes.

Usage (from backend/):
  .\.venv\Scripts\python.exe issue_auth_code.py --reg-no 24091A0579 --purpose activation
  .\.venv\Scripts\python.exe issue_auth_code.py --reg-no FAC001 --purpose password_reset --ttl-minutes 30
"""

import argparse
import sys

from sqlalchemy import func

import auth_models  # noqa: F401 — ensure auth tables are registered on Base
from auth_security import issue_auth_code, log_security_event
from database import Base, SessionLocal, engine
from models import User


def issue_code_for_reg_no(
    reg_no: str,
    purpose: str,
    ttl_minutes: int | None = None,
    issued_by: str = "admin_cli",
) -> tuple[str, str]:
    """Issue a hashed single-use code for a user and return (plain_code, expires_iso)."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = (
            db.query(User)
            .filter(func.lower(User.reg_no) == reg_no.strip().lower())
            .first()
        )
        if user is None:
            raise LookupError(f"User with reg_no '{reg_no}' not found.")

        plain_code, row = issue_auth_code(
            db=db,
            user=user,
            purpose=purpose,
            ttl_minutes=ttl_minutes,
            issued_by=issued_by,
        )
        log_security_event(
            db,
            event_type="auth_code_issued",
            user_id=user.id,
            identifier=user.reg_no,
            success=True,
            detail=f"Issued {purpose} code via {issued_by}",
            commit=False,
        )
        db.commit()
        return plain_code, row.expires_at.isoformat()
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Issue a single-use activation or password-reset code."
    )
    parser.add_argument("--reg-no", required=True, help="Student reg_no or faculty/admin ID")
    parser.add_argument(
        "--purpose",
        required=True,
        choices=["activation", "password_reset"],
        help="Code purpose",
    )
    parser.add_argument(
        "--ttl-minutes",
        type=int,
        default=None,
        help="Optional expiry in minutes (default: 1440 for activation, 30 for password_reset)",
    )
    args = parser.parse_args()

    try:
        plain_code, expires_iso = issue_code_for_reg_no(
            reg_no=args.reg_no,
            purpose=args.purpose,
            ttl_minutes=args.ttl_minutes,
        )
    except LookupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"User:       {args.reg_no.strip().upper()}")
    print(f"Purpose:    {args.purpose}")
    print(f"Code:       {plain_code}")
    print(f"Expires UTC:{expires_iso}")
    print("Note: Share this code securely. It is stored hashed and cannot be viewed again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
