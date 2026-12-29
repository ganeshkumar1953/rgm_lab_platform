"""Create 10 test student accounts (TEST01..TEST10) for local/LAN testing."""

from auth import hash_password
from database import Base, SessionLocal, engine
from models import User

TEST_STUDENT_COUNT = 10
DEFAULT_PASSWORD = "testpass123"


def create_test_students() -> None:
    """Idempotently insert TEST01..TEST10 student accounts into the database."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    created = 0
    skipped = 0
    try:
        for i in range(1, TEST_STUDENT_COUNT + 1):
            reg_no = f"TEST{i:02d}"
            existing = db.query(User).filter(User.reg_no == reg_no).first()
            if existing is not None:
                skipped += 1
                continue
            db.add(
                User(
                    name=f"Test Student {i:02d}",
                    reg_no=reg_no,
                    password_hash=hash_password(DEFAULT_PASSWORD),
                    role="student",
                )
            )
            created += 1
        db.commit()
    finally:
        db.close()

    print(
        f"Done: created {created}, already existed {skipped}. "
        f"Accounts: TEST01..TEST{TEST_STUDENT_COUNT:02d} (password: {DEFAULT_PASSWORD})"
    )


if __name__ == "__main__":
    create_test_students()
