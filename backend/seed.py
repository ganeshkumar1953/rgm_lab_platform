"""Seed initial sample users (one faculty, two students)."""

from sqlalchemy.orm import Session

from auth import hash_password
from models import User

# Initial accounts created automatically if their reg_no is not yet in the DB
SEED_USERS = [
    {
        "name": "Dr. Priya Nair",
        "reg_no": "FAC001",
        "password": "faculty123",
        "role": "faculty",
    },
    {
        "name": "Arun Kumar",
        "reg_no": "STU001",
        "password": "student123",
        "role": "student",
    },
    {
        "name": "Meera Devi",
        "reg_no": "STU002",
        "password": "student123",
        "role": "student",
    },
]


def seed_users(db: Session) -> None:
    """Insert seeded accounts if they do not already exist."""
    for entry in SEED_USERS:
        existing = db.query(User).filter(User.reg_no == entry["reg_no"]).first()
        if existing is None:
            db.add(
                User(
                    name=entry["name"],
                    reg_no=entry["reg_no"],
                    password_hash=hash_password(entry["password"]),
                    role=entry["role"],
                )
            )
    db.commit()
