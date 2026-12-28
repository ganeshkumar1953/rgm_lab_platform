"""SQLAlchemy database models."""

from sqlalchemy import CheckConstraint, Column, Integer, String

from database import Base


class User(Base):
    """Represents a student or faculty user."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('student', 'faculty')", name="ck_users_role"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    reg_no = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, nullable=False)  # "student" or "faculty"
