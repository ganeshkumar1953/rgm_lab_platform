"""SQLAlchemy database models."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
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
    """Represents an admin, faculty, or student user."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'student', 'faculty')", name="ck_users_role"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    reg_no = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, nullable=False)  # "admin", "student", or "faculty"
    email = Column(String, unique=True, index=True, nullable=True)
    phone = Column(String, unique=True, index=True, nullable=True)
    is_activated = Column(Boolean, nullable=False, default=False, server_default="0")
    activated_at = Column(DateTime, nullable=True)
    must_change_password = Column(Boolean, nullable=False, default=False, server_default="0")
    token_version = Column(Integer, nullable=False, default=1, server_default="1")
    totp_secret = Column(String, nullable=True)
    totp_pending_secret = Column(String, nullable=True)
    totp_enabled = Column(Boolean, nullable=False, default=False, server_default="0")


class Lab(Base):
    """Laboratory subject managed by admins."""

    __tablename__ = "labs"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    branch = Column(String, nullable=False)
    year = Column(String, nullable=False)
    semester = Column(String, nullable=False)
    academic_year = Column(String, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class Batch(Base):
    """Student batch / section for an academic term."""

    __tablename__ = "batches"
    __table_args__ = (
        UniqueConstraint("name", "academic_year", name="uq_batch_name_year"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, index=True)
    branch = Column(String, nullable=False)
    year = Column(String, nullable=False)
    semester = Column(String, nullable=False)
    academic_year = Column(String, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class FacultyAssignment(Base):
    """Maps a faculty member to a lab and batch/section."""

    __tablename__ = "faculty_assignments"
    __table_args__ = (
        UniqueConstraint(
            "faculty_id",
            "lab_id",
            "batch_id",
            name="uq_faculty_lab_batch",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    faculty_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    lab_id = Column(Integer, ForeignKey("labs.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    assigned_at = Column(DateTime, nullable=False, default=utc_now)


class StudentEnrollment(Base):
    """Maps a student user to a batch/section."""

    __tablename__ = "student_enrollments"
    __table_args__ = (
        UniqueConstraint("student_id", "batch_id", name="uq_student_batch"),
    )

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    enrolled_at = Column(DateTime, nullable=False, default=utc_now)


class Experiment(Base):
    """Lab experiment created by faculty."""

    __tablename__ = "experiments"

    id = Column(Integer, primary_key=True, index=True)
    number = Column(Integer, index=True, nullable=False)
    title = Column(String, nullable=False)
    aim = Column(Text, nullable=False)
    description = Column(Text, nullable=False)
    algorithm = Column(Text, nullable=False)
    experiment_date = Column(Date, nullable=True)
    # Nullable for backward compatibility with legacy global experiments;
    # unscoped rows (NULL lab_id/batch_id) are hidden from students and faculty
    # until an admin assigns them to a lab and batch.
    lab_id = Column(Integer, ForeignKey("labs.id"), nullable=True, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=True, index=True)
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
    marks = Column(Integer, nullable=True)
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
    marks = Column(Integer, nullable=True)
    submitted_at = Column(DateTime, nullable=False, default=utc_now)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)


class StudentDraft(Base):
    """Private, persistent student code draft per experiment (separate from submissions)."""

    __tablename__ = "student_drafts"
    __table_args__ = (
        UniqueConstraint("experiment_id", "student_id", name="uq_draft_exp_student"),
    )

    id = Column(Integer, primary_key=True, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    code = Column(Text, nullable=False, default="")
    result = Column(Text, nullable=False, default="")
    last_run_code_hash = Column(String, nullable=True)
    last_run_exit_code = Column(Integer, nullable=True)
    last_run_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class Dataset(Base):
    """Secure metadata for user personal or experiment-specific datasets."""

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint("scope IN ('personal', 'experiment')", name="ck_datasets_scope"),
    )

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=True, index=True)
    scope = Column(String, nullable=False)  # "personal" or "experiment"
    original_filename = Column(String, nullable=False)
    stored_rel_path = Column(String, unique=True, nullable=False)
    file_ext = Column(String, nullable=False)
    content_type = Column(String, nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class Notification(Base):
    """In-app notification for students, faculty, and admins."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "recipient_id",
            "dedupe_key",
            name="uq_notification_recipient_dedupe",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    recipient_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    type = Column(String, nullable=False, index=True)
    title = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    related_entity_type = Column(String, nullable=True)
    related_entity_id = Column(Integer, nullable=True)
    dedupe_key = Column(String, nullable=True)
    is_read = Column(Boolean, nullable=False, default=False, index=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)


class TimetableSlot(Base):
    """Weekly timetabled lab session for a lab and batch/section."""

    __tablename__ = "timetable_slots"
    __table_args__ = (
        CheckConstraint("day_of_week >= 0 AND day_of_week <= 6", name="ck_tt_day_of_week"),
    )

    id = Column(Integer, primary_key=True, index=True)
    lab_id = Column(Integer, ForeignKey("labs.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    day_of_week = Column(Integer, nullable=False, index=True)  # 0=Mon .. 6=Sun
    start_time = Column(String, nullable=False)  # "HH:MM" 24-hour local time
    end_time = Column(String, nullable=False)  # "HH:MM" 24-hour local time
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class Holiday(Base):
    """College holiday date where regular timetabled labs are closed unless overridden."""

    __tablename__ = "holidays"

    id = Column(Integer, primary_key=True, index=True)
    holiday_date = Column(Date, unique=True, nullable=False, index=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class SessionOverride(Base):
    """Date-specific makeup, rescheduled, cancelled, or substitute session override."""

    __tablename__ = "session_overrides"
    __table_args__ = (
        CheckConstraint(
            "override_type IN ('makeup', 'rescheduled', 'cancelled')",
            name="ck_override_type",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    lab_id = Column(Integer, ForeignKey("labs.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    override_date = Column(Date, nullable=False, index=True)
    start_time = Column(String, nullable=False)  # "HH:MM"
    end_time = Column(String, nullable=False)  # "HH:MM"
    override_type = Column(String, nullable=False, default="makeup")
    substitute_faculty_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    note = Column(String, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utc_now)


class ExperimentUnlock(Base):
    """Per-section unlock state for an experiment (absent rows default to unlocked)."""

    __tablename__ = "experiment_unlocks"
    __table_args__ = (
        UniqueConstraint("experiment_id", "batch_id", name="uq_unlock_exp_batch"),
    )

    id = Column(Integer, primary_key=True, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    is_unlocked = Column(Boolean, nullable=False, default=True)
    unlocked_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class MarkAuditLog(Base):
    """Audit trail for all faculty mark assignments and changes."""

    __tablename__ = "mark_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id"), nullable=False, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    changed_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    old_marks = Column(Integer, nullable=True)
    new_marks = Column(Integer, nullable=True)
    reason = Column(String, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utc_now)
