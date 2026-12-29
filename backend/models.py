"""SQLAlchemy database models."""

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from database import Base


def utc_now() -> datetime:
    """Return current UTC timestamp (naive UTC works cleanly with SQLite)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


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


class Experiment(Base):
    """Lab experiment created by faculty."""

    __tablename__ = "experiments"

    id = Column(Integer, primary_key=True, index=True)
    number = Column(Integer, unique=True, index=True, nullable=False)
    title = Column(String, nullable=False)
    aim = Column(Text, nullable=False)
    description = Column(Text, nullable=False)
    algorithm = Column(Text, nullable=False)
    experiment_date = Column(Date, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class Submission(Base):
    """Student submission for an experiment (one active row per student per experiment)."""

    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('submitted', 'approved', 'changes_requested')",
            name="ck_submissions_status",
        ),
        UniqueConstraint("experiment_id", "student_id", name="uq_submission_exp_student"),
    )

    id = Column(Integer, primary_key=True, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    code = Column(Text, nullable=False)
    output = Column(Text, nullable=False, default="")
    stderr = Column(Text, nullable=False, default="")
    exit_code = Column(Integer, nullable=False, default=0)
    result = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="submitted")
    faculty_comment = Column(Text, nullable=False, default="")
    submitted_at = Column(DateTime, nullable=False, default=utc_now)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)


class SubmissionVersion(Base):
    """Immutable snapshot of each submission attempt and its review outcome."""

    __tablename__ = "submission_versions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('submitted', 'approved', 'changes_requested')",
            name="ck_submission_versions_status",
        ),
        UniqueConstraint(
            "submission_id",
            "version_number",
            name="uq_submission_version_num",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id"), nullable=False, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    code = Column(Text, nullable=False)
    output = Column(Text, nullable=False, default="")
    stderr = Column(Text, nullable=False, default="")
    exit_code = Column(Integer, nullable=False, default=0)
    result = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="submitted")
    faculty_comment = Column(Text, nullable=False, default="")
    submitted_at = Column(DateTime, nullable=False, default=utc_now)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
