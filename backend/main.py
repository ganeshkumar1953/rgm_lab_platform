"""FastAPI entry point for auth, Python code runner, experiments, and submissions."""

import asyncio
from datetime import date, datetime, time as dt_time
import difflib
import hashlib
import re
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from allocation_pdf import apply_allocation_mappings, preview_allocation_pdf
import auth_models  # noqa: F401 — register auth tables on Base
from auth import (
    SETUP_2FA_TOKEN_EXPIRE_MINUTES,
    create_access_token,
    get_access_token_expire_minutes,
    get_current_user,
    get_current_user_and_token,
    get_user_for_2fa_setup,
    get_user_for_password_change,
    hash_password,
    require_admin,
    require_faculty,
    require_student,
    revoke_token_jti,
    verify_password,
)
from auth_models import SecurityEvent
from auth_schemas import (
    ActivateAccountRequest,
    AdminIssueAuthCodeRequest,
    AdminIssueAuthCodeResponse,
    AdminUserContactUpdate,
    ChangePasswordRequest,
    MessageResponse,
    OtcRequest,
    PasswordResetRequest,
    SecurityEventOut,
    TotpConfirmRequest,
    TotpConfirmResponse,
    TotpDisableRequest,
    TotpSetupResponse,
)
from auth_security import (
    COLLEGE_EMAIL_DOMAIN,
    OTC_TTL_MINUTES,
    build_totp_uri,
    check_auth_rate_limit,
    check_login_lockout,
    check_otc_resend_cooldown,
    clear_login_lockout,
    consume_recovery_code,
    generate_totp_secret,
    is_auth_strict,
    issue_auth_code,
    log_security_event,
    normalize_phone,
    record_failed_login,
    replace_recovery_codes,
    reset_rate_limits,
    resolve_user_by_identifier,
    send_otc_email,
    validate_password_strength,
    verify_and_consume_auth_code,
    verify_totp_code,
)
from database import Base, SessionLocal, engine, get_db
from datasets import (
    build_dataset_preview,
    delete_dataset_file,
    get_dataset_mount_spec,
    resolve_dataset_path,
    save_dataset_bytes,
    validate_dataset_content,
)
from exec_queue import (
    JobConflictError,
    QueueFullError,
    UserConcurrencyLimitError,
    execution_queue,
)
from models import (
    Batch,
    Dataset,
    Experiment,
    ExperimentUnlock,
    FacultyAssignment,
    Holiday,
    Lab,
    MarkAuditLog,
    SessionOverride,
    StudentDraft,
    StudentEnrollment,
    Submission,
    SubmissionVersion,
    TimetableSlot,
    User,
    utc_now,
)
from record_pdf import build_record_pdf
from roster_import import process_roster
from runner import (
    SandboxUnavailableError,
    cleanup_abandoned_containers,
    run_python_code,
)
from schemas import (
    AdminAssignmentImportOut,
    AdminActivityItemOut,
    AdminProgressRowOut,
    AdminSubstituteCreate,
    AdminUserCreate,
    AllocationPdfApplyRequest,
    AllocationPdfApplyResponse,
    AllocationPdfPreviewResponse,
    BatchCreate,
    BatchOut,
    BatchUpdate,
    DatasetOut,
    DatasetPreviewOut,
    DraftOut,
    DraftUpsertRequest,
    ExperimentCreate,
    ExperimentDateUpdate,
    ExperimentDetailOut,
    ExperimentScopeUpdate,
    ExperimentSummaryOut,
    ExperimentUnlockUpdate,
    FacultyAssignmentCreate,
    FacultyAssignmentOut,
    FacultyAssignmentUpdate,
    FacultyRescheduleCreate,
    FacultySectionOut,
    FacultyStudentOut,
    FacultySubmissionOut,
    HolidayCreate,
    HolidayOut,
    JobStatusOut,
    LabCreate,
    LabOut,
    LabUpdate,
    LoginRequest,
    MarkAuditLogOut,
    OpenLabSlotOut,
    QueueStatusOut,
    RosterImportResponse,
    RunCodeRequest,
    RunCodeResponse,
    SessionOverrideOut,
    SimilarCodeMatchOut,
    StudentEnrollmentCreate,
    StudentEnrollmentOut,
    StudentEnrollmentUpdate,
    StudentSessionStatusOut,
    SubmissionCreate,
    SubmissionOut,
    SubmissionReopenRequest,
    SubmissionReviewRequest,
    SubmissionVersionOut,
    TimetableSlotCreate,
    TimetableSlotOut,
    TokenResponse,
    UserOut,
)
from seed import seed_experiments, seed_users


def _migrate_users_role_constraint() -> None:
    """Rebuild SQLite `users` table if its CHECK constraint lacks the 'admin' role."""
    from sqlalchemy import text

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'")
        ).fetchone()
        if not row or not row[0] or "'admin'" in row[0]:
            return

    # Disable foreign_keys outside transaction so dropping `users` doesn't cascade/fail
    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("BEGIN")
        try:
            cur.execute(
                """
                CREATE TABLE users_new (
                    id INTEGER NOT NULL PRIMARY KEY,
                    name VARCHAR NOT NULL,
                    reg_no VARCHAR NOT NULL UNIQUE,
                    password_hash VARCHAR NOT NULL,
                    role VARCHAR NOT NULL,
                    CONSTRAINT ck_users_role CHECK (role IN ('admin', 'student', 'faculty'))
                )
                """
            )
            cur.execute(
                "INSERT INTO users_new (id, name, reg_no, password_hash, role) "
                "SELECT id, name, reg_no, password_hash, role FROM users"
            )
            cur.execute("DROP TABLE users")
            cur.execute("ALTER TABLE users_new RENAME TO users")
            cur.execute("CREATE INDEX IF NOT EXISTS ix_users_id ON users (id)")
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_reg_no ON users (reg_no)")
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise
        finally:
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    finally:
        raw_conn.close()


def _migrate_db() -> None:
    """Apply safe, idempotent schema and data updates without losing existing rows."""
    from sqlalchemy import text

    _migrate_users_role_constraint()

    with engine.begin() as conn:
        user_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(users)"))
        ]
        user_additions = [
            ("email", "ALTER TABLE users ADD COLUMN email VARCHAR"),
            ("phone", "ALTER TABLE users ADD COLUMN phone VARCHAR"),
            ("is_activated", "ALTER TABLE users ADD COLUMN is_activated BOOLEAN NOT NULL DEFAULT 0"),
            ("activated_at", "ALTER TABLE users ADD COLUMN activated_at DATETIME"),
            ("must_change_password", "ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT 0"),
            ("token_version", "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1"),
            ("totp_secret", "ALTER TABLE users ADD COLUMN totp_secret VARCHAR"),
            ("totp_pending_secret", "ALTER TABLE users ADD COLUMN totp_pending_secret VARCHAR"),
            ("totp_enabled", "ALTER TABLE users ADD COLUMN totp_enabled BOOLEAN NOT NULL DEFAULT 0"),
        ]
        for col_name, ddl in user_additions:
            if col_name not in user_cols:
                conn.execute(text(ddl))
        conn.execute(
            text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)")
        )
        conn.execute(
            text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_phone ON users (phone)")
        )

        auth_code_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(auth_codes)"))
        ]
        if auth_code_cols and "attempts" not in auth_code_cols:
            conn.execute(
                text("ALTER TABLE auth_codes ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
            )

        cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(experiments)"))
        ]
        if "experiment_date" not in cols:
            conn.execute(
                text("ALTER TABLE experiments ADD COLUMN experiment_date DATE")
            )
        if "lab_id" not in cols:
            conn.execute(
                text("ALTER TABLE experiments ADD COLUMN lab_id INTEGER REFERENCES labs(id)")
            )
        if "batch_id" not in cols:
            conn.execute(
                text("ALTER TABLE experiments ADD COLUMN batch_id INTEGER REFERENCES batches(id)")
            )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_experiments_lab_id ON experiments (lab_id)")
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_experiments_batch_id ON experiments (batch_id)")
        )
        idx_row = conn.execute(
            text(
                "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'ix_experiments_number'"
            )
        ).fetchone()
        if idx_row and idx_row[0] and "UNIQUE" in idx_row[0].upper():
            conn.execute(text("DROP INDEX ix_experiments_number"))
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_experiments_number ON experiments (number)")
        )

        draft_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(student_drafts)"))
        ]
        if "last_run_code_hash" not in draft_cols:
            conn.execute(
                text("ALTER TABLE student_drafts ADD COLUMN last_run_code_hash VARCHAR")
            )
        if "last_run_exit_code" not in draft_cols:
            conn.execute(
                text("ALTER TABLE student_drafts ADD COLUMN last_run_exit_code INTEGER")
            )
        if "last_run_at" not in draft_cols:
            conn.execute(
                text("ALTER TABLE student_drafts ADD COLUMN last_run_at DATETIME")
            )

        sub_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(submissions)"))
        ]
        if "marks" not in sub_cols:
            conn.execute(text("ALTER TABLE submissions ADD COLUMN marks INTEGER"))

        ver_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(submission_versions)"))
        ]
        if "marks" not in ver_cols:
            conn.execute(text("ALTER TABLE submission_versions ADD COLUMN marks INTEGER"))

        # Rename legacy demo student IDs to college-style register numbers in place
        for old_reg, new_reg in (("STU001", "24091A0579"), ("STU002", "24091A0580")):
            old_row = conn.execute(
                text("SELECT id FROM users WHERE reg_no = :old"), {"old": old_reg}
            ).fetchone()
            new_row = conn.execute(
                text("SELECT id FROM users WHERE reg_no = :new"), {"new": new_reg}
            ).fetchone()
            if old_row is not None and new_row is None:
                conn.execute(
                    text("UPDATE users SET reg_no = :new WHERE id = :id"),
                    {"new": new_reg, "id": old_row[0]},
                )

        # Backfill version 1 for any existing submission without version history
        missing_subs = conn.execute(
            text(
                """
                SELECT s.id, s.experiment_id, s.student_id, s.code, s.output,
                       s.stderr, s.exit_code, s.result, s.status,
                       s.faculty_comment, s.submitted_at, s.reviewed_by, s.reviewed_at
                FROM submissions s
                WHERE NOT EXISTS (
                    SELECT 1 FROM submission_versions v WHERE v.submission_id = s.id
                )
                """
            )
        ).fetchall()
        for row in missing_subs:
            conn.execute(
                text(
                    """
                    INSERT INTO submission_versions (
                        submission_id, experiment_id, student_id, version_number,
                        code, output, stderr, exit_code, result, status,
                        faculty_comment, submitted_at, reviewed_by, reviewed_at
                    ) VALUES (
                        :submission_id, :experiment_id, :student_id, 1,
                        :code, :output, :stderr, :exit_code, :result, :status,
                        :faculty_comment, :submitted_at, :reviewed_by, :reviewed_at
                    )
                    """
                ),
                {
                    "submission_id": row[0],
                    "experiment_id": row[1],
                    "student_id": row[2],
                    "code": row[3],
                    "output": row[4],
                    "stderr": row[5],
                    "exit_code": row[6],
                    "result": row[7],
                    "status": row[8],
                    "faculty_comment": row[9],
                    "submitted_at": row[10],
                    "reviewed_by": row[11],
                    "reviewed_at": row[12],
                },
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create/migrate tables, clean abandoned sandbox containers, and seed defaults."""
    Base.metadata.create_all(bind=engine)
    _migrate_db()
    cleanup_abandoned_containers()
    execution_queue.ensure_started()
    db = SessionLocal()
    try:
        seed_users(db)
        seed_experiments(db)
    finally:
        db.close()
    yield
    execution_queue.shutdown()


app = FastAPI(title="College Lab Platform API", lifespan=lifespan)

# Allow localhost and private LAN origins (10.x, 172.16-31.x, 192.168.x)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=(
        r"^https?://("
        r"localhost|127\.0\.0\.1|"
        r"10\.\d+\.\d+\.\d+|"
        r"192\.168\.\d+\.\d+|"
        r"172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+"
        r")(:\d+)?$"
    ),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


def _to_submission_out(sub: Submission) -> SubmissionOut:
    """Serialize a Submission row."""
    return SubmissionOut(
        id=sub.id,
        experiment_id=sub.experiment_id,
        student_id=sub.student_id,
        code=sub.code,
        output=sub.output,
        stderr=sub.stderr,
        exit_code=sub.exit_code,
        result=sub.result,
        status=sub.status,
        faculty_comment=sub.faculty_comment,
        marks=sub.marks,
        submitted_at=sub.submitted_at,
        reviewed_at=sub.reviewed_at,
    )


def _get_faculty_student_ids(db: Session, faculty_id: int) -> set[int]:
    """Return student IDs actively enrolled in active batches assigned to or substituted by this faculty."""
    pairs = _get_faculty_lab_batch_pairs(db, faculty_id)
    if not pairs:
        return set()
    batch_ids = {b for _, b in pairs}
    rows = (
        db.query(StudentEnrollment.student_id)
        .join(Batch, StudentEnrollment.batch_id == Batch.id)
        .filter(
            StudentEnrollment.batch_id.in_(batch_ids),
            StudentEnrollment.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


def _get_faculty_lab_batch_pairs(db: Session, faculty_id: int) -> set[tuple[int, int]]:
    """Return active (lab_id, batch_id) pairs assigned to or substituted today by this faculty."""
    rows = (
        db.query(FacultyAssignment.lab_id, FacultyAssignment.batch_id)
        .join(Lab, FacultyAssignment.lab_id == Lab.id)
        .join(Batch, FacultyAssignment.batch_id == Batch.id)
        .filter(
            FacultyAssignment.faculty_id == faculty_id,
            FacultyAssignment.is_active.is_(True),
            Lab.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .distinct()
        .all()
    )
    pairs = {(row[0], row[1]) for row in rows}
    today = datetime.now().date()
    sub_rows = (
        db.query(SessionOverride.lab_id, SessionOverride.batch_id)
        .join(Lab, SessionOverride.lab_id == Lab.id)
        .join(Batch, SessionOverride.batch_id == Batch.id)
        .filter(
            SessionOverride.substitute_faculty_id == faculty_id,
            SessionOverride.override_date == today,
            SessionOverride.override_type != "cancelled",
            Lab.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .distinct()
        .all()
    )
    pairs.update((row[0], row[1]) for row in sub_rows)
    return pairs


def _get_student_batch_ids(db: Session, student_id: int) -> set[int]:
    """Return active batch IDs in which the student is enrolled."""
    rows = (
        db.query(StudentEnrollment.batch_id)
        .join(Batch, StudentEnrollment.batch_id == Batch.id)
        .filter(
            StudentEnrollment.student_id == student_id,
            StudentEnrollment.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


def _get_active_lab_ids(db: Session) -> set[int]:
    """Return IDs of active labs."""
    rows = db.query(Lab.id).filter(Lab.is_active.is_(True)).all()
    return {row[0] for row in rows}


def _get_faculty_lab_ids(db: Session, faculty_id: int) -> set[int]:
    """Return active lab IDs assigned to this faculty member across all active batches."""
    return {lab_id for lab_id, _ in _get_faculty_lab_batch_pairs(db, faculty_id)}


def _get_student_lab_ids(db: Session, student_id: int) -> set[int]:
    """Return active lab IDs linked to any active batch the student is enrolled in."""
    student_batches = _get_student_batch_ids(db, student_id)
    if not student_batches:
        return set()
    rows = (
        db.query(FacultyAssignment.lab_id)
        .join(Lab, FacultyAssignment.lab_id == Lab.id)
        .join(Batch, FacultyAssignment.batch_id == Batch.id)
        .filter(
            FacultyAssignment.batch_id.in_(student_batches),
            FacultyAssignment.is_active.is_(True),
            Lab.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


def _can_faculty_access_experiment(db: Session, faculty_id: int, exp: Experiment) -> bool:
    """Return True if the experiment is scoped to the faculty's assigned section and (if faculty-created) owned by them."""
    if exp.lab_id is None:
        return False
    if exp.batch_id is None:
        return exp.lab_id in _get_faculty_lab_ids(db, faculty_id)
    if (exp.lab_id, exp.batch_id) not in _get_faculty_lab_batch_pairs(db, faculty_id):
        return False
    if exp.created_by != faculty_id:
        creator = db.query(User.role).filter(User.id == exp.created_by).first()
        if creator is not None and creator[0] == "faculty":
            return False
    return True


def _is_experiment_unlocked_for_student(
    db: Session, student_id: int, exp: Experiment
) -> bool:
    """Return True if the experiment is unlocked for the student's relevant batch(es)."""
    student_batches = _get_student_batch_ids(db, student_id)
    if exp.batch_id is not None:
        row = (
            db.query(ExperimentUnlock)
            .filter(
                ExperimentUnlock.experiment_id == exp.id,
                ExperimentUnlock.batch_id == exp.batch_id,
            )
            .first()
        )
        return True if row is None else bool(row.is_unlocked)

    if not student_batches:
        return True
    rows = (
        db.query(ExperimentUnlock)
        .filter(
            ExperimentUnlock.experiment_id == exp.id,
            ExperimentUnlock.batch_id.in_(student_batches),
        )
        .all()
    )
    if not rows:
        return True
    return any(bool(r.is_unlocked) for r in rows)


def _get_student_session_status(
    db: Session, student_id: int, now_local: Optional[datetime] = None
) -> dict:
    """Resolve currently open timetabled lab(s) and period-end timestamp for a student."""
    now = now_local or datetime.now()
    today = now.date()
    hhmm = now.strftime("%H:%M")

    enrollments = (
        db.query(StudentEnrollment, Batch)
        .join(Batch, StudentEnrollment.batch_id == Batch.id)
        .filter(
            StudentEnrollment.student_id == student_id,
            StudentEnrollment.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .all()
    )
    enrolled_batch_ids = [b.id for _, b in enrollments]
    batch_by_id = {b.id: b for _, b in enrollments}

    if not enrolled_batch_ids:
        return {
            "timetable_configured": False,
            "is_holiday": False,
            "holiday_name": None,
            "open_labs": [],
            "period_end_at": None,
            "server_time": now.isoformat(),
        }

    all_slots = (
        db.query(TimetableSlot)
        .filter(
            TimetableSlot.batch_id.in_(enrolled_batch_ids),
            TimetableSlot.is_active.is_(True),
        )
        .all()
    )
    all_overrides = (
        db.query(SessionOverride)
        .filter(SessionOverride.batch_id.in_(enrolled_batch_ids))
        .all()
    )

    if not all_slots and not all_overrides:
        return {
            "timetable_configured": False,
            "is_holiday": False,
            "holiday_name": None,
            "open_labs": [],
            "period_end_at": None,
            "server_time": now.isoformat(),
        }

    holiday = db.query(Holiday).filter(Holiday.holiday_date == today).first()
    is_holiday = holiday is not None
    holiday_name = holiday.name if holiday else None

    student_lab_ids = _get_student_lab_ids(db, student_id)
    active_labs = {
        lab.id: lab
        for lab in db.query(Lab).filter(Lab.is_active.is_(True)).all()
    }

    today_overrides = [ov for ov in all_overrides if ov.override_date == today]
    cancelled_or_rescheduled = {
        (ov.lab_id, ov.batch_id)
        for ov in today_overrides
        if ov.override_type in ("cancelled", "rescheduled")
    }

    open_slots_map: dict[tuple[int, int], dict] = {}

    # Makeup / rescheduled overrides open the session even on holidays
    for ov in today_overrides:
        if ov.override_type not in ("makeup", "rescheduled"):
            continue
        if ov.lab_id not in active_labs or ov.lab_id not in student_lab_ids:
            continue
        if ov.start_time <= hhmm < ov.end_time:
            lab = active_labs[ov.lab_id]
            batch = batch_by_id[ov.batch_id]
            end_dt = datetime.combine(today, dt_time.fromisoformat(ov.end_time))
            open_slots_map[(ov.lab_id, ov.batch_id)] = {
                "lab_id": lab.id,
                "lab_code": lab.code,
                "lab_name": lab.name,
                "batch_id": batch.id,
                "batch_name": batch.name,
                "start_time": ov.start_time,
                "end_time": ov.end_time,
                "period_end_at": end_dt.isoformat(),
            }

    if not is_holiday:
        for slot in all_slots:
            if slot.day_of_week != now.weekday():
                continue
            if (slot.lab_id, slot.batch_id) in cancelled_or_rescheduled:
                continue
            if slot.lab_id not in active_labs or slot.lab_id not in student_lab_ids:
                continue
            if slot.start_time <= hhmm < slot.end_time:
                lab = active_labs[slot.lab_id]
                batch = batch_by_id[slot.batch_id]
                end_dt = datetime.combine(today, dt_time.fromisoformat(slot.end_time))
                open_slots_map.setdefault(
                    (slot.lab_id, slot.batch_id),
                    {
                        "lab_id": lab.id,
                        "lab_code": lab.code,
                        "lab_name": lab.name,
                        "batch_id": batch.id,
                        "batch_name": batch.name,
                        "start_time": slot.start_time,
                        "end_time": slot.end_time,
                        "period_end_at": end_dt.isoformat(),
                    },
                )

    open_labs = sorted(
        open_slots_map.values(),
        key=lambda item: (item["period_end_at"], item["lab_id"]),
    )
    period_end_at = open_labs[0]["period_end_at"] if open_labs else None
    return {
        "timetable_configured": True,
        "is_holiday": is_holiday,
        "holiday_name": holiday_name,
        "open_labs": open_labs,
        "period_end_at": period_end_at,
        "server_time": now.isoformat(),
    }


def _can_student_access_experiment(db: Session, student_id: int, exp: Experiment) -> bool:
    """Return True if the experiment is scoped, unlocked, and in an open timetabled lab for this student."""
    if exp.lab_id is None:
        return False
    if exp.batch_id is None:
        if exp.lab_id not in _get_student_lab_ids(db, student_id):
            return False
    else:
        if exp.batch_id not in _get_student_batch_ids(db, student_id):
            return False
        lab = db.query(Lab).filter(Lab.id == exp.lab_id).first()
        if lab is None or not lab.is_active:
            return False

    if not _is_experiment_unlocked_for_student(db, student_id, exp):
        return False

    session_info = _get_student_session_status(db, student_id)
    if session_info["timetable_configured"]:
        open_lab_ids = {s["lab_id"] for s in session_info["open_labs"]}
        if exp.lab_id not in open_lab_ids:
            return False
        if exp.batch_id is not None:
            open_pairs = {(s["lab_id"], s["batch_id"]) for s in session_info["open_labs"]}
            if (exp.lab_id, exp.batch_id) not in open_pairs:
                return False
    return True


def _validate_experiment_scope(
    db: Session, lab_id: int, batch_id: Optional[int]
) -> tuple[Lab, Optional[Batch]]:
    """Validate that lab (and optional batch) exist and are active for experiment scoping."""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab not found")
    if not lab.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot scope experiment to an inactive lab",
        )

    if batch_id is None:
        return lab, None

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    if not batch.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot scope experiment to an inactive batch",
        )
    return lab, batch


# --- Authentication ---


def _format_lock_detail(seconds_left: int) -> str:
    """Return a readable lockout error message for the remaining duration."""
    minutes, seconds = divmod(max(1, seconds_left), 60)
    if minutes and seconds:
        wait_text = f"{minutes}m {seconds}s"
    elif minutes:
        wait_text = f"{minutes} minute(s)"
    else:
        wait_text = f"{seconds} second(s)"
    return (
        f"Too many failed login attempts. Login is locked for this registration "
        f"number. Try again in {wait_text}."
    )


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _enforce_auth_rate_limit(request: Request, db: Session, bucket: str, identifier: str = "") -> None:
    ip = _client_ip(request)
    if not check_auth_rate_limit(f"{bucket}:{ip}", now_fn=time.time):
        log_security_event(
            db,
            event_type="rate_limited",
            identifier=identifier or None,
            ip_address=ip,
            success=False,
            detail=f"Rate limit exceeded on {bucket}",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again in a minute.",
        )


def _reset_login_lockouts() -> None:
    """Clear rate limits and persistent login lockouts (used by tests)."""
    reset_rate_limits()
    from sqlalchemy import text

    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM login_lockouts"))
    except Exception:
        pass


@app.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Authenticate by reg_no, reg_no@rgmcet.edu.in, or (faculty/admin) email/phone."""
    identifier = (payload.identifier or payload.reg_no or "").strip()
    ip = _client_ip(request)
    _enforce_auth_rate_limit(request, db, "login", identifier)

    remaining = check_login_lockout(db, identifier, now_fn=time.time)
    if remaining is not None:
        log_security_event(
            db,
            event_type="login_locked",
            identifier=identifier,
            ip_address=ip,
            success=False,
            detail="Login attempt while locked out",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=_format_lock_detail(remaining),
        )

    user = resolve_user_by_identifier(db, identifier)
    if user is None or not verify_password(payload.password, user.password_hash):
        triggered_lock = record_failed_login(db, identifier, now_fn=time.time)
        log_security_event(
            db,
            event_type="login_failed",
            user_id=user.id if user else None,
            identifier=identifier,
            ip_address=ip,
            success=False,
            detail="Invalid credentials" + (" (account locked)" if triggered_lock else ""),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid registration number or password",
        )

    strict = is_auth_strict()
    if strict and not user.is_activated:
        log_security_event(
            db,
            event_type="login_blocked_unactivated",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=False,
            detail="Account not activated under AUTH_STRICT",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account activation required. Activate your account with an admin-issued code.",
        )

    # TOTP 2FA verification for faculty/admin when enabled
    if user.role in ("faculty", "admin") and user.totp_enabled:
        used_recovery = False
        if payload.totp_code:
            ok_2fa = verify_totp_code(user.totp_secret, payload.totp_code)
        elif payload.recovery_code:
            ok_2fa = consume_recovery_code(db, user.id, payload.recovery_code)
            used_recovery = ok_2fa
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="2FA code required",
            )

        if not ok_2fa:
            triggered_lock = record_failed_login(db, identifier, now_fn=time.time)
            log_security_event(
                db,
                event_type="totp_failed",
                user_id=user.id,
                identifier=user.reg_no,
                ip_address=ip,
                success=False,
                detail="Invalid 2FA or recovery code"
                + (" (account locked)" if triggered_lock else ""),
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid 2FA or recovery code",
            )
        if used_recovery:
            log_security_event(
                db,
                event_type="recovery_code_used",
                user_id=user.id,
                identifier=user.reg_no,
                ip_address=ip,
                success=True,
                detail="Single-use 2FA recovery code consumed",
                commit=False,
            )

    clear_login_lockout(db, identifier)

    # Accounts with temporary passwords must change password before accessing normal endpoints
    if user.must_change_password:
        token = create_access_token(
            user_id=user.id,
            role=user.role,
            token_version=user.token_version or 1,
            scope="password_change",
        )
        log_security_event(
            db,
            event_type="login_password_change_required",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=True,
            detail="Issued restricted password_change token for temporary password",
        )
        return TokenResponse(
            access_token=token,
            expires_in=get_access_token_expire_minutes(user.role) * 60,
            requires_2fa_setup=False,
            requires_password_change=True,
        )

    # Under AUTH_STRICT, faculty/admin without 2FA get a restricted 2fa_setup token
    if strict and user.role in ("faculty", "admin") and not user.totp_enabled:
        token = create_access_token(
            user_id=user.id,
            role=user.role,
            token_version=user.token_version or 1,
            scope="2fa_setup",
        )
        log_security_event(
            db,
            event_type="login_2fa_setup_required",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=True,
            detail="Issued restricted 2fa_setup token under AUTH_STRICT",
        )
        return TokenResponse(
            access_token=token,
            expires_in=SETUP_2FA_TOKEN_EXPIRE_MINUTES * 60,
            requires_2fa_setup=True,
        )

    token = create_access_token(
        user_id=user.id,
        role=user.role,
        token_version=user.token_version or 1,
        scope="access",
    )
    log_security_event(
        db,
        event_type="login_success",
        user_id=user.id,
        identifier=user.reg_no,
        ip_address=ip,
        success=True,
        detail="Authenticated successfully",
    )
    return TokenResponse(
        access_token=token,
        expires_in=get_access_token_expire_minutes(user.role) * 60,
        requires_2fa_setup=False,
    )


@app.post("/auth/activate", response_model=MessageResponse)
def activate_account(
    payload: ActivateAccountRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Activate an existing account using reg_no/faculty ID and an admin-issued single-use code."""
    ip = _client_ip(request)
    _enforce_auth_rate_limit(request, db, "activate", payload.identifier)

    user = resolve_user_by_identifier(db, payload.identifier)
    if user is None:
        log_security_event(
            db,
            event_type="activation_failed",
            identifier=payload.identifier,
            ip_address=ip,
            success=False,
            detail="Account not found",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid account identifier or activation code.",
        )

    try:
        validate_password_strength(payload.new_password, user.reg_no, user.email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    code_row = verify_and_consume_auth_code(db, user.id, "activation", payload.code)
    if code_row is None:
        log_security_event(
            db,
            event_type="activation_failed",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=False,
            detail="Invalid, used, or expired activation code",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, used, or expired activation code.",
        )

    now = utc_now()
    user.password_hash = hash_password(payload.new_password)
    user.is_activated = True
    user.activated_at = now
    user.token_version = (user.token_version or 1) + 1
    clear_login_lockout(db, user.reg_no)
    log_security_event(
        db,
        event_type="account_activated",
        user_id=user.id,
        identifier=user.reg_no,
        ip_address=ip,
        success=True,
        detail="Account activated with single-use code",
        commit=False,
    )
    db.commit()
    return MessageResponse(detail="Account activated successfully. You can now log in.")


@app.post("/auth/otc", response_model=MessageResponse)
def request_student_otc(
    payload: OtcRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Email a single-use 10-minute OTC to <reg_no>@rgmcet.edu.in (students only)."""
    ip = _client_ip(request)
    _enforce_auth_rate_limit(request, db, "otc", payload.identifier)

    user = resolve_user_by_identifier(db, payload.identifier)
    if user is None or user.role != "student":
        log_security_event(
            db,
            event_type="otc_rejected",
            user_id=user.id if user else None,
            identifier=payload.identifier,
            ip_address=ip,
            success=False,
            detail="Student account not found or non-student requested OTC",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student account not found. Enter a valid student reg_no or college email.",
        )

    wait_seconds = check_otc_resend_cooldown(db, user.id, payload.purpose)
    if wait_seconds is not None:
        log_security_event(
            db,
            event_type="otc_cooldown",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=False,
            detail=f"OTC resend cooldown active ({wait_seconds}s remaining)",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {wait_seconds} second(s) before requesting another code.",
        )

    target_email = f"{user.reg_no.upper()}{COLLEGE_EMAIL_DOMAIN}"
    plain_code, _ = issue_auth_code(
        db=db,
        user=user,
        purpose=payload.purpose,
        ttl_minutes=OTC_TTL_MINUTES,
        issued_by="student_otc",
    )
    db.flush()

    try:
        send_otc_email(
            to_email=target_email,
            reg_no=user.reg_no,
            purpose=payload.purpose,
            plain_code=plain_code,
        )
    except RuntimeError as exc:
        db.rollback()
        log_security_event(
            db,
            event_type="otc_send_failed",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=False,
            detail="SMTP service not configured",
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception:
        db.rollback()
        log_security_event(
            db,
            event_type="otc_send_failed",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=False,
            detail="SMTP delivery failed",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to send one-time code email. Please try again shortly.",
        )

    log_security_event(
        db,
        event_type="otc_sent",
        user_id=user.id,
        identifier=user.reg_no,
        ip_address=ip,
        success=True,
        detail=f"Sent {payload.purpose} OTC to {target_email}",
        commit=False,
    )
    db.commit()
    return MessageResponse(
        detail=f"A one-time code has been sent to {target_email}. It expires in {OTC_TTL_MINUTES} minutes."
    )


@app.post("/auth/logout", response_model=MessageResponse)
def logout(
    request: Request,
    user_and_token: tuple[User, dict] = Depends(get_current_user_and_token),
    db: Session = Depends(get_db),
):
    """Revoke the current JWT immediately."""
    user, token_payload = user_and_token
    revoke_token_jti(db, token_payload)
    log_security_event(
        db,
        event_type="logout",
        user_id=user.id,
        identifier=user.reg_no,
        ip_address=_client_ip(request),
        success=True,
        detail="Token revoked via logout",
    )
    return MessageResponse(detail="Logged out successfully.")


@app.post("/auth/change-password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_user_for_password_change),
    db: Session = Depends(get_db),
):
    """Change password for the logged-in user and revoke all active tokens."""
    ip = _client_ip(request)
    if not verify_password(payload.current_password, current_user.password_hash):
        log_security_event(
            db,
            event_type="password_change_failed",
            user_id=current_user.id,
            identifier=current_user.reg_no,
            ip_address=ip,
            success=False,
            detail="Incorrect current password",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    try:
        validate_password_strength(
            payload.new_password, current_user.reg_no, current_user.email
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    current_user.password_hash = hash_password(payload.new_password)
    current_user.must_change_password = False
    current_user.token_version = (current_user.token_version or 1) + 1
    log_security_event(
        db,
        event_type="password_changed",
        user_id=current_user.id,
        identifier=current_user.reg_no,
        ip_address=ip,
        success=True,
        detail="Password changed; all tokens revoked",
        commit=False,
    )
    db.commit()
    return MessageResponse(detail="Password updated. Please log in again.")


@app.post("/auth/password-reset", response_model=MessageResponse)
def reset_password(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Reset password using an admin-issued single-use expiring code."""
    ip = _client_ip(request)
    _enforce_auth_rate_limit(request, db, "password_reset", payload.identifier)

    user = resolve_user_by_identifier(db, payload.identifier)
    if user is None:
        log_security_event(
            db,
            event_type="password_reset_failed",
            identifier=payload.identifier,
            ip_address=ip,
            success=False,
            detail="Account not found",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid account identifier or reset code.",
        )

    try:
        validate_password_strength(payload.new_password, user.reg_no, user.email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    code_row = verify_and_consume_auth_code(db, user.id, "password_reset", payload.code)
    if code_row is None:
        log_security_event(
            db,
            event_type="password_reset_failed",
            user_id=user.id,
            identifier=user.reg_no,
            ip_address=ip,
            success=False,
            detail="Invalid, used, or expired reset code",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, used, or expired reset code.",
        )

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.token_version = (user.token_version or 1) + 1
    clear_login_lockout(db, user.reg_no)
    log_security_event(
        db,
        event_type="password_reset",
        user_id=user.id,
        identifier=user.reg_no,
        ip_address=ip,
        success=True,
        detail="Password reset via admin-issued code; all tokens revoked",
        commit=False,
    )
    db.commit()
    return MessageResponse(detail="Password reset successfully. Please log in.")


@app.post("/auth/2fa/setup", response_model=TotpSetupResponse)
def setup_2fa(
    request: Request,
    current_user: User = Depends(get_user_for_2fa_setup),
    db: Session = Depends(get_db),
):
    """Generate a pending TOTP secret and otpauth URI for faculty or admin users."""
    if current_user.role not in ("faculty", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="2FA is available for faculty and admin accounts only.",
        )
    secret = generate_totp_secret()
    current_user.totp_pending_secret = secret
    log_security_event(
        db,
        event_type="totp_setup",
        user_id=current_user.id,
        identifier=current_user.reg_no,
        ip_address=_client_ip(request),
        success=True,
        detail="Generated pending TOTP secret",
        commit=False,
    )
    db.commit()
    return TotpSetupResponse(
        secret=secret,
        otpauth_uri=build_totp_uri(current_user.reg_no, secret),
    )


@app.post("/auth/2fa/confirm", response_model=TotpConfirmResponse)
def confirm_2fa(
    payload: TotpConfirmRequest,
    request: Request,
    current_user: User = Depends(get_user_for_2fa_setup),
    db: Session = Depends(get_db),
):
    """Verify the first TOTP code, enable 2FA, and return 8 one-time recovery codes."""
    if current_user.role not in ("faculty", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="2FA is available for faculty and admin accounts only.",
        )
    if not current_user.totp_pending_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Run /auth/2fa/setup before confirming 2FA.",
        )
    if not verify_totp_code(current_user.totp_pending_secret, payload.totp_code):
        log_security_event(
            db,
            event_type="totp_failed",
            user_id=current_user.id,
            identifier=current_user.reg_no,
            ip_address=_client_ip(request),
            success=False,
            detail="Invalid TOTP code during 2FA confirmation",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid 2FA code.",
        )

    current_user.totp_secret = current_user.totp_pending_secret
    current_user.totp_pending_secret = None
    current_user.totp_enabled = True
    recovery_codes = replace_recovery_codes(db, current_user.id)
    log_security_event(
        db,
        event_type="totp_enabled",
        user_id=current_user.id,
        identifier=current_user.reg_no,
        ip_address=_client_ip(request),
        success=True,
        detail="TOTP 2FA enabled and recovery codes generated",
        commit=False,
    )
    db.commit()
    return TotpConfirmResponse(
        detail="2FA enabled. Save these recovery codes securely; they will not be shown again.",
        recovery_codes=recovery_codes,
    )


@app.post("/auth/2fa/disable", response_model=MessageResponse)
def disable_2fa(
    payload: TotpDisableRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Disable TOTP 2FA for faculty/admin after verifying password and TOTP/recovery code."""
    if current_user.role not in ("faculty", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="2FA is available for faculty and admin accounts only.",
        )
    if not current_user.totp_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA is not enabled on this account.",
        )
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    ok_2fa = False
    if payload.totp_code:
        ok_2fa = verify_totp_code(current_user.totp_secret, payload.totp_code)
    elif payload.recovery_code:
        ok_2fa = consume_recovery_code(db, current_user.id, payload.recovery_code)
    if not ok_2fa:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid 2FA or recovery code required to disable 2FA.",
        )

    current_user.totp_secret = None
    current_user.totp_pending_secret = None
    current_user.totp_enabled = False
    db.query(auth_models.RecoveryCode).filter(
        auth_models.RecoveryCode.user_id == current_user.id
    ).delete()
    log_security_event(
        db,
        event_type="totp_disabled",
        user_id=current_user.id,
        identifier=current_user.reg_no,
        ip_address=_client_ip(request),
        success=True,
        detail="TOTP 2FA disabled",
        commit=False,
    )
    db.commit()
    return MessageResponse(detail="2FA disabled.")


@app.post("/admin/auth/codes", response_model=AdminIssueAuthCodeResponse, status_code=status.HTTP_201_CREATED)
def admin_issue_auth_code(
    payload: AdminIssueAuthCodeRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Issue a single-use expiring activation or password-reset code (admin only)."""
    from sqlalchemy import func

    user = (
        db.query(User)
        .filter(func.lower(User.reg_no) == payload.reg_no.strip().lower())
        .first()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    plain_code, row = issue_auth_code(
        db=db,
        user=user,
        purpose=payload.purpose,
        ttl_minutes=payload.ttl_minutes,
        issued_by=admin.reg_no,
    )
    log_security_event(
        db,
        event_type="auth_code_issued",
        user_id=user.id,
        identifier=user.reg_no,
        ip_address=_client_ip(request),
        success=True,
        detail=f"Issued {payload.purpose} code by {admin.reg_no}",
        commit=False,
    )
    db.commit()
    return AdminIssueAuthCodeResponse(
        user_id=user.id,
        reg_no=user.reg_no,
        purpose=payload.purpose,
        code=plain_code,
        expires_at=row.expires_at,
    )


@app.patch("/admin/users/{user_id}/contact", response_model=UserOut)
def admin_update_user_contact(
    user_id: int,
    payload: AdminUserContactUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Set or update a user's email and phone (admin only, enables faculty email/phone login)."""
    from sqlalchemy import func

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if payload.email is not None:
        cleaned_email = payload.email.strip().lower() or None
        if cleaned_email:
            conflict = (
                db.query(User)
                .filter(func.lower(User.email) == cleaned_email, User.id != user.id)
                .first()
            )
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Email is already in use.",
                )
        user.email = cleaned_email

    if payload.phone is not None:
        cleaned_phone = normalize_phone(payload.phone) or None
        if cleaned_phone:
            conflict = (
                db.query(User)
                .filter(User.phone == cleaned_phone, User.id != user.id)
                .first()
            )
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Phone number is already in use.",
                )
        user.phone = cleaned_phone

    db.commit()
    db.refresh(user)
    return user


@app.get("/admin/security-events", response_model=list[SecurityEventOut])
def admin_list_security_events(
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List recent secret-free security audit events (admin only)."""
    query = db.query(SecurityEvent)
    if event_type:
        query = query.filter(SecurityEvent.event_type == event_type)
    return (
        query.order_by(SecurityEvent.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@app.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user's details."""
    return current_user


# --- Code Runner ---


def _resolve_dataset_mounts(
    db: Session,
    user: User,
    dataset_ids: list[int],
    experiment_id: Optional[int] = None,
) -> list[str]:
    """Validate requested dataset IDs and build read-only Docker mount specs."""
    if not dataset_ids:
        return []

    mounts: list[str] = []
    seen_ids: set[int] = set()
    seen_filenames: set[str] = set()

    for ds_id in dataset_ids:
        if ds_id < 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Dataset IDs must be positive integers.",
            )
        if ds_id in seen_ids:
            continue
        seen_ids.add(ds_id)

        ds, owner = _get_dataset_or_404(db, ds_id)
        if not _can_read_dataset(db, user, ds, owner):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You do not have permission to access dataset {ds_id}.",
            )
        if (
            experiment_id is not None
            and ds.scope == "experiment"
            and ds.experiment_id != experiment_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Dataset {ds_id} belongs to a different experiment.",
            )

        try:
            host_path, mount_arg = get_dataset_mount_spec(
                ds.stored_rel_path, ds.original_filename
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        if not host_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dataset {ds_id} file is missing from storage.",
            )

        target_name = mount_arg.rsplit(":/datasets/", 1)[1][:-3]
        if target_name in seen_filenames:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate dataset filename '{target_name}' cannot be mounted in the same run.",
            )
        seen_filenames.add(target_name)
        mounts.append(mount_arg)

    return mounts


async def _execute_via_queue(
    request: Request,
    user_id: int,
    code: str,
    dataset_mounts: list[str],
) -> dict:
    """Submit a run to the bounded execution queue, cancelling on client disconnect."""
    try:
        job = execution_queue.submit(
            user_id=user_id,
            code=code,
            dataset_mounts=dataset_mounts,
        )
    except (QueueFullError, UserConcurrencyLimitError) as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except SandboxUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    while not job.done_event.is_set():
        if await request.is_disconnected():
            try:
                execution_queue.cancel_job(job.job_id)
            except JobConflictError:
                pass
            raise HTTPException(
                status_code=499,
                detail="Client disconnected; execution cancelled.",
            )
        await asyncio.sleep(0.05)

    if job.status == "completed" and job.result is not None:
        return job.result
    if job.status == "cancelled":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=job.error or "Execution was cancelled.",
        )
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=job.error or "Code execution service is unavailable.",
    )


@app.post("/run", response_model=RunCodeResponse)
async def run_code(
    payload: RunCodeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Run Python code inside the isolated Docker sandbox via the bounded queue."""
    if payload.experiment_id is not None and current_user.role == "student":
        _get_accessible_experiment_for_student(db, payload.experiment_id, current_user.id)

    dataset_mounts = _resolve_dataset_mounts(db, current_user, payload.dataset_ids)
    result = await _execute_via_queue(
        request=request,
        user_id=current_user.id,
        code=payload.code,
        dataset_mounts=dataset_mounts,
    )

    if payload.experiment_id is not None and current_user.role == "student":
        code_hash = hashlib.sha256(payload.code.encode("utf-8")).hexdigest()
        now = utc_now()
        draft = (
            db.query(StudentDraft)
            .filter(
                StudentDraft.experiment_id == payload.experiment_id,
                StudentDraft.student_id == current_user.id,
            )
            .first()
        )
        if draft is None:
            draft = StudentDraft(
                experiment_id=payload.experiment_id,
                student_id=current_user.id,
                code=payload.code,
                result="",
                last_run_code_hash=code_hash,
                last_run_exit_code=result["exit_code"],
                last_run_at=now,
                created_at=now,
                updated_at=now,
            )
            db.add(draft)
        else:
            draft.last_run_code_hash = code_hash
            draft.last_run_exit_code = result["exit_code"]
            draft.last_run_at = now
        db.commit()

    return RunCodeResponse(**result)


@app.get("/student/session-status", response_model=StudentSessionStatusOut)
def get_student_session_status(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Return active timetabled lab sessions and period-end time for the student."""
    return StudentSessionStatusOut(**_get_student_session_status(db, student.id))


@app.get("/queue/status", response_model=QueueStatusOut)
def get_queue_status(current_user: User = Depends(get_current_user)):
    """Return current execution queue utilization and limits."""
    return QueueStatusOut(**execution_queue.get_status_snapshot())


_job_draft_meta: dict[str, tuple[int, int, str, str]] = {}


def _record_draft_run_state(
    db: Session,
    student_id: int,
    experiment_id: int,
    code: str,
    code_hash: str,
    exit_code: int,
) -> None:
    now = utc_now()
    draft = (
        db.query(StudentDraft)
        .filter(
            StudentDraft.experiment_id == experiment_id,
            StudentDraft.student_id == student_id,
        )
        .first()
    )
    if draft is None:
        draft = StudentDraft(
            experiment_id=experiment_id,
            student_id=student_id,
            code=code,
            result="",
            last_run_code_hash=code_hash,
            last_run_exit_code=exit_code,
            last_run_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(draft)
    else:
        draft.last_run_code_hash = code_hash
        draft.last_run_exit_code = exit_code
        draft.last_run_at = now
    db.commit()


@app.post("/jobs", response_model=JobStatusOut)
def submit_run_job(
    payload: RunCodeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Enqueue Python code execution and immediately return job status + queue position."""
    if payload.experiment_id is not None and current_user.role == "student":
        _get_accessible_experiment_for_student(db, payload.experiment_id, current_user.id)
    dataset_mounts = _resolve_dataset_mounts(db, current_user, payload.dataset_ids)
    try:
        job = execution_queue.submit(
            user_id=current_user.id,
            code=payload.code,
            dataset_mounts=dataset_mounts,
        )
    except QueueFullError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except UserConcurrencyLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except SandboxUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    if payload.experiment_id is not None and current_user.role == "student":
        code_hash = hashlib.sha256(payload.code.encode("utf-8")).hexdigest()
        _job_draft_meta[job.job_id] = (current_user.id, payload.experiment_id, payload.code, code_hash)

    return JobStatusOut(
        job_id=job.job_id,
        status=job.status,
        queue_position=execution_queue.get_queue_position(job.job_id),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error=job.error,
        result=RunCodeResponse(**job.result) if job.result is not None else None,
    )


@app.get("/jobs/{job_id}", response_model=JobStatusOut)
def get_job_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch status of an execution job (owner or admin only)."""
    job = execution_queue.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found",
        )
    if job.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only view your own execution jobs",
        )
    if job.status == "completed" and job.result is not None and job.job_id in _job_draft_meta:
        sid, exp_id, code_str, code_hash = _job_draft_meta.pop(job.job_id)
        _record_draft_run_state(db, sid, exp_id, code_str, code_hash, job.result["exit_code"])
    elif job.status in ("failed", "cancelled"):
        _job_draft_meta.pop(job.job_id, None)
    return JobStatusOut(
        job_id=job.job_id,
        status=job.status,
        queue_position=execution_queue.get_queue_position(job.job_id),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error=job.error,
        result=RunCodeResponse(**job.result) if job.result is not None else None,
    )


@app.post("/jobs/{job_id}/cancel", response_model=JobStatusOut)
def cancel_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
):
    """Cancel a queued or running execution job (owner or admin only)."""
    existing = execution_queue.get_job(job_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found",
        )
    if existing.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only cancel your own execution jobs",
        )
    try:
        job = execution_queue.cancel_job(job_id)
    except JobConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return JobStatusOut(
        job_id=job.job_id,
        status=job.status,
        queue_position=None,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error=job.error,
        result=RunCodeResponse(**job.result) if job.result is not None else None,
    )


# --- Experiments ---


@app.get("/experiments", response_model=list[ExperimentSummaryOut])
def list_experiments(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List experiments scoped by role.

    Legacy unscoped experiments (NULL lab_id/batch_id) are intentionally hidden
    from students and faculty until an admin assigns them to a lab and batch.
    """
    experiments = db.query(Experiment).order_by(Experiment.number.asc()).all()
    labs_by_id = {lab.id: lab for lab in db.query(Lab).all()}
    items: list[ExperimentSummaryOut] = []

    if current_user.role == "student":
        visible_exps = [
            exp
            for exp in experiments
            if _can_student_access_experiment(db, current_user.id, exp)
        ]
        own_subs = (
            db.query(Submission)
            .filter(Submission.student_id == current_user.id)
            .all()
        )
        sub_by_exp = {sub.experiment_id: sub for sub in own_subs}

        for exp in visible_exps:
            sub = sub_by_exp.get(exp.id)
            lab = labs_by_id.get(exp.lab_id) if exp.lab_id else None
            items.append(
                ExperimentSummaryOut(
                    id=exp.id,
                    number=exp.number,
                    title=exp.title,
                    aim=exp.aim,
                    description=exp.description,
                    algorithm=exp.algorithm,
                    experiment_date=exp.experiment_date,
                    lab_id=exp.lab_id,
                    lab_code=lab.code if lab else None,
                    lab_name=lab.name if lab else None,
                    batch_id=exp.batch_id,
                    created_at=exp.created_at,
                    my_status=sub.status if sub else "not_started",
                    my_faculty_comment=sub.faculty_comment if sub else "",
                    my_submitted_at=sub.submitted_at if sub else None,
                )
            )
    elif current_user.role == "faculty":
        allowed_pairs = _get_faculty_lab_batch_pairs(db, current_user.id)
        allowed_student_ids = _get_faculty_student_ids(db, current_user.id)
        visible_exps = [
            exp
            for exp in experiments
            if _can_faculty_access_experiment(db, current_user.id, exp)
        ]
        visible_exp_ids = [exp.id for exp in visible_exps]
        unlock_rows = (
            db.query(ExperimentUnlock)
            .filter(ExperimentUnlock.experiment_id.in_(visible_exp_ids))
            .all()
            if visible_exp_ids
            else []
        )
        unlock_map = {(r.experiment_id, r.batch_id): bool(r.is_unlocked) for r in unlock_rows}

        for exp in visible_exps:
            if not allowed_student_ids:
                count = 0
            elif exp.batch_id is None:
                count = (
                    db.query(Submission)
                    .filter(
                        Submission.experiment_id == exp.id,
                        Submission.student_id.in_(allowed_student_ids),
                    )
                    .count()
                )
            else:
                count = (
                    db.query(Submission)
                    .join(
                        StudentEnrollment,
                        StudentEnrollment.student_id == Submission.student_id,
                    )
                    .filter(
                        Submission.experiment_id == exp.id,
                        Submission.student_id.in_(allowed_student_ids),
                        StudentEnrollment.batch_id == exp.batch_id,
                        StudentEnrollment.is_active.is_(True),
                    )
                    .count()
                )
            exp_batches = (
                [b for l, b in allowed_pairs if l == exp.lab_id]
                if exp.batch_id is None
                else [exp.batch_id]
            )
            unlock_states = {
                b_id: unlock_map.get((exp.id, b_id), True)
                for b_id in exp_batches
            }
            lab = labs_by_id.get(exp.lab_id) if exp.lab_id else None
            items.append(
                ExperimentSummaryOut(
                    id=exp.id,
                    number=exp.number,
                    title=exp.title,
                    aim=exp.aim,
                    description=exp.description,
                    algorithm=exp.algorithm,
                    experiment_date=exp.experiment_date,
                    lab_id=exp.lab_id,
                    lab_code=lab.code if lab else None,
                    lab_name=lab.name if lab else None,
                    batch_id=exp.batch_id,
                    created_at=exp.created_at,
                    submission_count=count,
                    unlock_states=unlock_states,
                )
            )
    else:
        # Admins can see all experiments, including unscoped legacy ones
        for exp in experiments:
            count = (
                db.query(Submission)
                .filter(Submission.experiment_id == exp.id)
                .count()
            )
            lab = labs_by_id.get(exp.lab_id) if exp.lab_id else None
            items.append(
                ExperimentSummaryOut(
                    id=exp.id,
                    number=exp.number,
                    title=exp.title,
                    aim=exp.aim,
                    description=exp.description,
                    algorithm=exp.algorithm,
                    experiment_date=exp.experiment_date,
                    lab_id=exp.lab_id,
                    lab_code=lab.code if lab else None,
                    lab_name=lab.name if lab else None,
                    batch_id=exp.batch_id,
                    created_at=exp.created_at,
                    submission_count=count,
                )
            )

    return items


@app.get("/experiments/{experiment_id}", response_model=ExperimentDetailOut)
def get_experiment(
    experiment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return experiment details (scoped by batch/lab for students and faculty)."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )

    my_submission = None
    if current_user.role == "student":
        if not _can_student_access_experiment(db, current_user.id, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this experiment",
            )
        sub = (
            db.query(Submission)
            .filter(
                Submission.experiment_id == exp.id,
                Submission.student_id == current_user.id,
            )
            .first()
        )
        if sub is not None:
            my_submission = _to_submission_out(sub)
    elif current_user.role == "faculty":
        if not _can_faculty_access_experiment(db, current_user.id, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this experiment's lab and batch",
            )

    return ExperimentDetailOut(
        id=exp.id,
        number=exp.number,
        title=exp.title,
        aim=exp.aim,
        description=exp.description,
        algorithm=exp.algorithm,
        experiment_date=exp.experiment_date,
        lab_id=exp.lab_id,
        batch_id=exp.batch_id,
        created_at=exp.created_at,
        my_submission=my_submission,
    )


@app.post(
    "/experiments",
    response_model=ExperimentDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def create_experiment(
    payload: ExperimentCreate,
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Create a new lab experiment scoped to one assigned section (lab, batch)."""
    active_pairs = _get_faculty_lab_batch_pairs(db, faculty.id)
    if payload.lab_id is None and payload.batch_id is None:
        if len(active_pairs) == 1:
            resolved_lab_id, resolved_batch_id = next(iter(active_pairs))
        elif len(active_pairs) == 0:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You have no active lab and batch assignments",
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Multiple active sections found; specify lab_id and batch_id",
            )
    elif payload.lab_id is None or payload.batch_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both lab_id and batch_id (section) are required",
        )
    else:
        resolved_lab_id, resolved_batch_id = payload.lab_id, payload.batch_id
        _validate_experiment_scope(db, resolved_lab_id, resolved_batch_id)
        if (resolved_lab_id, resolved_batch_id) not in active_pairs:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only create experiments for your assigned labs and batches",
            )

    existing = (
        db.query(Experiment)
        .filter(
            Experiment.number == payload.number,
            Experiment.lab_id == resolved_lab_id,
            Experiment.batch_id == resolved_batch_id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Experiment number {payload.number} already exists in this section",
        )

    exp = Experiment(
        number=payload.number,
        title=payload.title.strip(),
        aim=payload.aim.strip(),
        description=payload.description.strip(),
        algorithm=payload.algorithm.strip(),
        experiment_date=payload.experiment_date,
        lab_id=resolved_lab_id,
        batch_id=resolved_batch_id,
        created_by=faculty.id,
    )
    db.add(exp)
    db.commit()
    db.refresh(exp)

    return ExperimentDetailOut(
        id=exp.id,
        number=exp.number,
        title=exp.title,
        aim=exp.aim,
        description=exp.description,
        algorithm=exp.algorithm,
        experiment_date=exp.experiment_date,
        lab_id=exp.lab_id,
        batch_id=exp.batch_id,
        created_at=exp.created_at,
        my_submission=None,
    )


@app.patch("/experiments/{experiment_id}", response_model=ExperimentDetailOut)
def update_experiment_date(
    experiment_id: int,
    payload: ExperimentDateUpdate,
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Set or edit an experiment's date (assigned faculty only)."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )
    if not _can_faculty_access_experiment(db, faculty.id, exp):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only manage experiments for your assigned labs and batches",
        )

    exp.experiment_date = payload.experiment_date
    db.commit()
    db.refresh(exp)
    return ExperimentDetailOut(
        id=exp.id,
        number=exp.number,
        title=exp.title,
        aim=exp.aim,
        description=exp.description,
        algorithm=exp.algorithm,
        experiment_date=exp.experiment_date,
        lab_id=exp.lab_id,
        batch_id=exp.batch_id,
        created_at=exp.created_at,
        my_submission=None,
    )


    return _to_submission_out(sub)


# --- Private Student Code Drafts (Milestone 2F) ---


def _get_accessible_experiment_for_student(
    db: Session,
    experiment_id: int,
    student_id: int,
) -> Experiment:
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )
    if not _can_student_access_experiment(db, student_id, exp):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this experiment",
        )
    return exp


@app.get("/experiments/{experiment_id}/draft", response_model=Optional[DraftOut])
def get_student_draft(
    experiment_id: int,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Fetch the logged-in student's private draft for an accessible experiment."""
    exp = _get_accessible_experiment_for_student(db, experiment_id, student.id)
    return (
        db.query(StudentDraft)
        .filter(
            StudentDraft.experiment_id == exp.id,
            StudentDraft.student_id == student.id,
        )
        .first()
    )


@app.put("/experiments/{experiment_id}/draft", response_model=DraftOut)
def save_student_draft(
    experiment_id: int,
    payload: DraftUpsertRequest,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Create or update the logged-in student's private draft (autosave-friendly)."""
    exp = _get_accessible_experiment_for_student(db, experiment_id, student.id)
    existing_sub = (
        db.query(Submission)
        .filter(
            Submission.experiment_id == exp.id,
            Submission.student_id == student.id,
        )
        .first()
    )
    if existing_sub is not None and existing_sub.status == "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Approved submission is locked and cannot be edited.",
        )
    now = utc_now()
    draft = (
        db.query(StudentDraft)
        .filter(
            StudentDraft.experiment_id == exp.id,
            StudentDraft.student_id == student.id,
        )
        .first()
    )
    if draft is None:
        draft = StudentDraft(
            experiment_id=exp.id,
            student_id=student.id,
            code=payload.code,
            result=payload.result,
            created_at=now,
            updated_at=now,
        )
        db.add(draft)
    else:
        draft.code = payload.code
        draft.result = payload.result
        draft.updated_at = now

    db.commit()
    db.refresh(draft)
    return draft


# --- Dataset Management (Milestone 2G) ---


def _to_dataset_out(ds: Dataset, owner: User) -> DatasetOut:
    return DatasetOut(
        id=ds.id,
        owner_id=ds.owner_id,
        owner_name=owner.name,
        owner_reg_no=owner.reg_no,
        experiment_id=ds.experiment_id,
        scope=ds.scope,
        original_filename=ds.original_filename,
        file_ext=ds.file_ext,
        content_type=ds.content_type,
        size_bytes=ds.size_bytes,
        sha256=ds.sha256,
        created_at=ds.created_at,
    )


def _can_access_experiment_for_user(db: Session, user: User, exp: Experiment) -> bool:
    if user.role == "admin":
        return True
    if user.role == "faculty":
        return _can_faculty_access_experiment(db, user.id, exp)
    if user.role == "student":
        return _can_student_access_experiment(db, user.id, exp)
    return False


def _can_read_dataset(db: Session, user: User, ds: Dataset, owner: User) -> bool:
    if ds.scope == "personal" or ds.experiment_id is None:
        return ds.owner_id == user.id

    exp = db.query(Experiment).filter(Experiment.id == ds.experiment_id).first()
    if exp is None or not _can_access_experiment_for_user(db, user, exp):
        return False

    if user.role == "admin":
        return True
    if ds.owner_id == user.id:
        return True
    if user.role == "faculty":
        if owner.role == "student":
            return ds.owner_id in _get_faculty_student_ids(db, user.id)
        return True
    if user.role == "student":
        # Students can read faculty/admin-shared experiment datasets, never another student's
        return owner.role in ("faculty", "admin")
    return False


@app.post("/datasets", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    file: UploadFile = File(...),
    experiment_id: Optional[int] = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upload a personal or experiment-specific dataset (CSV, XLSX, JSON, ZIP)."""
    scope = "personal"
    if experiment_id is not None:
        exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
        if exp is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Experiment not found",
            )
        if not _can_access_experiment_for_user(db, current_user, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this experiment",
            )
        scope = "experiment"

    content = await file.read()
    try:
        safe_name, ext, content_type = validate_dataset_content(
            file.filename or "", content
        )
        stored_rel_path, sha256 = save_dataset_bytes(current_user.id, ext, content)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    ds = Dataset(
        owner_id=current_user.id,
        experiment_id=experiment_id,
        scope=scope,
        original_filename=safe_name,
        stored_rel_path=stored_rel_path,
        file_ext=ext,
        content_type=content_type,
        size_bytes=len(content),
        sha256=sha256,
    )
    db.add(ds)
    try:
        db.commit()
    except Exception:
        delete_dataset_file(stored_rel_path)
        raise
    db.refresh(ds)
    return _to_dataset_out(ds, current_user)


@app.get("/datasets", response_model=list[DatasetOut])
def list_datasets(
    experiment_id: Optional[int] = Query(default=None),
    scope: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List datasets accessible to the logged-in user."""
    if scope is not None and scope not in ("personal", "experiment"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid scope filter. Use 'personal' or 'experiment'.",
        )
    if experiment_id is not None:
        exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
        if exp is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Experiment not found",
            )
        if not _can_access_experiment_for_user(db, current_user, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this experiment",
            )

    query = db.query(Dataset, User).join(User, Dataset.owner_id == User.id)
    if experiment_id is not None:
        query = query.filter(Dataset.experiment_id == experiment_id)
    if scope is not None:
        query = query.filter(Dataset.scope == scope)

    rows = query.order_by(Dataset.created_at.desc()).all()
    return [
        _to_dataset_out(ds, owner)
        for ds, owner in rows
        if _can_read_dataset(db, current_user, ds, owner)
    ]


def _get_dataset_or_404(db: Session, dataset_id: int) -> tuple[Dataset, User]:
    row = (
        db.query(Dataset, User)
        .join(User, Dataset.owner_id == User.id)
        .filter(Dataset.id == dataset_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset not found",
        )
    return row


@app.get("/datasets/{dataset_id}/preview", response_model=DatasetPreviewOut)
def preview_dataset(
    dataset_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Preview an accessible dataset (CSV, XLSX, JSON, or ZIP)."""
    ds, owner = _get_dataset_or_404(db, dataset_id)
    if not _can_read_dataset(db, current_user, ds, owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this dataset",
        )
    try:
        preview = build_dataset_preview(ds.stored_rel_path, ds.file_ext)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return DatasetPreviewOut(
        dataset_id=ds.id,
        original_filename=ds.original_filename,
        file_ext=ds.file_ext,
        size_bytes=ds.size_bytes,
        preview=preview,
    )


@app.get("/datasets/{dataset_id}/download")
def download_dataset(
    dataset_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download an accessible dataset file."""
    ds, owner = _get_dataset_or_404(db, dataset_id)
    if not _can_read_dataset(db, current_user, ds, owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this dataset",
        )
    try:
        file_path = resolve_dataset_path(ds.stored_rel_path)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset file is missing from storage",
        )
    return FileResponse(
        path=str(file_path),
        media_type=ds.content_type,
        filename=ds.original_filename,
    )


@app.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    dataset_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a dataset (owner or admin only)."""
    ds, _ = _get_dataset_or_404(db, dataset_id)
    if ds.owner_id != current_user.id and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the dataset owner or an admin can delete this dataset",
        )
    if ds.experiment_id is not None and current_user.role != "admin":
        exp = db.query(Experiment).filter(Experiment.id == ds.experiment_id).first()
        if exp is None or not _can_access_experiment_for_user(db, current_user, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You no longer have access to this experiment",
            )

    rel_path = ds.stored_rel_path
    db.delete(ds)
    db.commit()
    delete_dataset_file(rel_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Submissions ---


@app.post("/experiments/{experiment_id}/submit", response_model=SubmissionOut)
async def submit_experiment(
    experiment_id: int,
    payload: SubmissionCreate,
    request: Request,
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Run the student's code on the backend and save or update their submission."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )
    if not _can_student_access_experiment(db, student.id, exp):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only submit to experiments in your enrolled batches",
        )

    existing_sub = (
        db.query(Submission)
        .filter(
            Submission.experiment_id == exp.id,
            Submission.student_id == student.id,
        )
        .first()
    )
    if existing_sub is not None and existing_sub.status == "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Approved submission is locked and cannot be edited.",
        )

    draft = (
        db.query(StudentDraft)
        .filter(
            StudentDraft.experiment_id == exp.id,
            StudentDraft.student_id == student.id,
        )
        .first()
    )
    if draft is not None and draft.last_run_exit_code is not None:
        code_hash = hashlib.sha256(payload.code.encode("utf-8")).hexdigest()
        if draft.last_run_code_hash != code_hash or draft.last_run_exit_code != 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Run your current code without errors before submitting.",
            )

    dataset_mounts = _resolve_dataset_mounts(
        db, student, payload.dataset_ids, experiment_id=exp.id
    )

    # Backend executes the code itself via the bounded queue; abort if unavailable/cancelled
    run_result = await _execute_via_queue(
        request=request,
        user_id=student.id,
        code=payload.code,
        dataset_mounts=dataset_mounts,
    )
    if run_result["exit_code"] != 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Code execution failed (non-zero exit code). Fix errors and run again before submitting.",
        )
    now = utc_now()

    sub = (
        db.query(Submission)
        .filter(
            Submission.experiment_id == exp.id,
            Submission.student_id == student.id,
        )
        .first()
    )

    if sub is None:
        sub = Submission(
            experiment_id=exp.id,
            student_id=student.id,
            code=payload.code,
            output=run_result["stdout"],
            stderr=run_result["stderr"],
            exit_code=run_result["exit_code"],
            result=payload.result.strip(),
            status="submitted",
            faculty_comment="",
            submitted_at=now,
        )
        db.add(sub)
        db.flush()
        next_version = 1
    else:
        # Resubmission updates the active row and appends a new history version
        sub.code = payload.code
        sub.output = run_result["stdout"]
        sub.stderr = run_result["stderr"]
        sub.exit_code = run_result["exit_code"]
        sub.result = payload.result.strip()
        sub.status = "submitted"
        sub.faculty_comment = ""
        sub.submitted_at = now
        sub.reviewed_by = None
        sub.reviewed_at = None
        db.flush()
        latest = (
            db.query(SubmissionVersion)
            .filter(SubmissionVersion.submission_id == sub.id)
            .order_by(SubmissionVersion.version_number.desc())
            .first()
        )
        next_version = (latest.version_number + 1) if latest is not None else 1

    # Save an immutable snapshot of this submission attempt
    db.add(
        SubmissionVersion(
            submission_id=sub.id,
            experiment_id=exp.id,
            student_id=student.id,
            version_number=next_version,
            code=sub.code,
            output=sub.output,
            stderr=sub.stderr,
            exit_code=sub.exit_code,
            result=sub.result,
            status="submitted",
            faculty_comment="",
            submitted_at=now,
        )
    )

    db.commit()
    db.refresh(sub)
    return _to_submission_out(sub)


@app.get("/submissions", response_model=list[FacultySubmissionOut])
def list_submissions(
    experiment_id: Optional[int] = Query(default=None),
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """List student submissions from the faculty member's assigned labs and batches."""
    allowed_student_ids = _get_faculty_student_ids(db, faculty.id)
    allowed_pairs = _get_faculty_lab_batch_pairs(db, faculty.id)
    if not allowed_student_ids or not allowed_pairs:
        return []

    query = (
        db.query(Submission, Experiment, User)
        .join(Experiment, Submission.experiment_id == Experiment.id)
        .join(User, Submission.student_id == User.id)
        .filter(Submission.student_id.in_(allowed_student_ids))
    )
    if experiment_id is not None:
        query = query.filter(Submission.experiment_id == experiment_id)

    allowed_lab_ids = _get_faculty_lab_ids(db, faculty.id)
    rows = [
        (sub, exp, stu)
        for sub, exp, stu in query.order_by(Submission.submitted_at.desc()).all()
        if exp.lab_id is not None
        and (
            (exp.batch_id is None and exp.lab_id in allowed_lab_ids)
            or (exp.batch_id is not None and (exp.lab_id, exp.batch_id) in allowed_pairs)
        )
    ]

    # Group normalized code by experiment_id to detect >= 80% similarity across students
    def _norm_code(src: str) -> str:
        lines = [
            ln.strip()
            for ln in (src or "").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        return "\n".join(lines)

    by_exp: dict[int, list[tuple[int, str, str, str]]] = {}
    for sub, _, stu in rows:
        norm = _norm_code(sub.code)
        if len(norm) >= 20:
            by_exp.setdefault(sub.experiment_id, []).append(
                (sub.student_id, stu.reg_no, stu.name, norm)
            )

    similar_by_sub_id: dict[int, list[SimilarCodeMatchOut]] = {}
    for sub, _, _ in rows:
        norm = _norm_code(sub.code)
        matches: list[SimilarCodeMatchOut] = []
        if len(norm) >= 20:
            for other_sid, other_reg, other_name, other_norm in by_exp.get(sub.experiment_id, []):
                if other_sid == sub.student_id:
                    continue
                ratio = difflib.SequenceMatcher(None, norm, other_norm).ratio()
                if ratio >= 0.80:
                    matches.append(
                        SimilarCodeMatchOut(
                            student_reg_no=other_reg,
                            student_name=other_name,
                            similarity_percent=int(round(ratio * 100)),
                        )
                    )
        similar_by_sub_id[sub.id] = matches

    return [
        FacultySubmissionOut(
            id=sub.id,
            experiment_id=sub.experiment_id,
            student_id=sub.student_id,
            code=sub.code,
            output=sub.output,
            stderr=sub.stderr,
            exit_code=sub.exit_code,
            result=sub.result,
            status=sub.status,
            faculty_comment=sub.faculty_comment,
            marks=sub.marks,
            submitted_at=sub.submitted_at,
            reviewed_at=sub.reviewed_at,
            experiment_number=exp.number,
            experiment_title=exp.title,
            student_name=stu.name,
            student_reg_no=stu.reg_no,
            similar_matches=similar_by_sub_id.get(sub.id, []),
        )
        for sub, exp, stu in rows
    ]


@app.patch("/submissions/{submission_id}/review", response_model=SubmissionOut)
def review_submission(
    submission_id: int,
    payload: SubmissionReviewRequest,
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Approve a submission or request changes with comment and optional marks (faculty only)."""
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found",
        )
    exp = db.query(Experiment).filter(Experiment.id == sub.experiment_id).first()
    if (
        sub.student_id not in _get_faculty_student_ids(db, faculty.id)
        or exp is None
        or not _can_faculty_access_experiment(db, faculty.id, exp)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only review submissions from students in your assigned labs and batches",
        )

    now = utc_now()
    comment = payload.comment.strip()
    old_marks = sub.marks
    new_marks = payload.marks if payload.marks is not None else sub.marks

    sub.status = payload.status
    sub.faculty_comment = comment
    sub.marks = new_marks
    sub.reviewed_by = faculty.id
    sub.reviewed_at = now

    if payload.marks is not None and payload.marks != old_marks:
        db.add(
            MarkAuditLog(
                submission_id=sub.id,
                experiment_id=sub.experiment_id,
                student_id=sub.student_id,
                changed_by=faculty.id,
                old_marks=old_marks,
                new_marks=new_marks,
                reason=comment or f"Review ({payload.status})",
                created_at=now,
            )
        )

    # Save the review status, comment, and marks against the latest version
    latest_version = (
        db.query(SubmissionVersion)
        .filter(SubmissionVersion.submission_id == sub.id)
        .order_by(SubmissionVersion.version_number.desc())
        .first()
    )
    if latest_version is None:
        latest_version = SubmissionVersion(
            submission_id=sub.id,
            experiment_id=sub.experiment_id,
            student_id=sub.student_id,
            version_number=1,
            code=sub.code,
            output=sub.output,
            stderr=sub.stderr,
            exit_code=sub.exit_code,
            result=sub.result,
            status=payload.status,
            faculty_comment=comment,
            marks=new_marks,
            submitted_at=sub.submitted_at,
            reviewed_by=faculty.id,
            reviewed_at=now,
        )
        db.add(latest_version)
    else:
        latest_version.status = payload.status
        latest_version.faculty_comment = comment
        latest_version.marks = new_marks
        latest_version.reviewed_by = faculty.id
        latest_version.reviewed_at = now

    db.commit()
    db.refresh(sub)
    return _to_submission_out(sub)


@app.post("/submissions/{submission_id}/reopen", response_model=SubmissionOut)
def reopen_submission(
    submission_id: int,
    payload: SubmissionReopenRequest,
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Reopen a locked approved submission so the student can edit and resubmit."""
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found",
        )
    exp = db.query(Experiment).filter(Experiment.id == sub.experiment_id).first()
    if (
        sub.student_id not in _get_faculty_student_ids(db, faculty.id)
        or exp is None
        or not _can_faculty_access_experiment(db, faculty.id, exp)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only reopen submissions from students in your assigned labs and batches",
        )
    now = utc_now()
    comment = payload.comment.strip() or "Reopened by faculty for revision."
    sub.status = "changes_requested"
    sub.faculty_comment = comment
    sub.reviewed_by = faculty.id
    sub.reviewed_at = now
    db.commit()
    db.refresh(sub)
    return _to_submission_out(sub)


@app.get("/submissions/{submission_id}/mark-logs", response_model=list[MarkAuditLogOut])
def list_submission_mark_logs(
    submission_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return mark-change audit history for a submission (faculty or admin)."""
    if current_user.role not in ("faculty", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Faculty or admin access required",
        )
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
    if current_user.role == "faculty":
        exp = db.query(Experiment).filter(Experiment.id == sub.experiment_id).first()
        if (
            sub.student_id not in _get_faculty_student_ids(db, current_user.id)
            or exp is None
            or not _can_faculty_access_experiment(db, current_user.id, exp)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this submission",
            )
    rows = (
        db.query(MarkAuditLog, User)
        .join(User, MarkAuditLog.changed_by == User.id)
        .filter(MarkAuditLog.submission_id == submission_id)
        .order_by(MarkAuditLog.created_at.desc(), MarkAuditLog.id.desc())
        .all()
    )
    return [
        MarkAuditLogOut(
            id=log.id,
            submission_id=log.submission_id,
            experiment_id=log.experiment_id,
            student_id=log.student_id,
            changed_by=log.changed_by,
            changed_by_name=actor.name,
            old_marks=log.old_marks,
            new_marks=log.new_marks,
            reason=log.reason,
            created_at=log.created_at,
        )
        for log, actor in rows
    ]


def _to_version_out(ver: SubmissionVersion, exp: Experiment, stu: User) -> SubmissionVersionOut:
    """Serialize a SubmissionVersion row with experiment and student details."""
    return SubmissionVersionOut(
        id=ver.id,
        submission_id=ver.submission_id,
        experiment_id=ver.experiment_id,
        experiment_number=exp.number,
        experiment_title=exp.title,
        student_id=ver.student_id,
        student_name=stu.name,
        student_reg_no=stu.reg_no,
        version_number=ver.version_number,
        code=ver.code,
        output=ver.output,
        stderr=ver.stderr,
        exit_code=ver.exit_code,
        result=ver.result,
        status=ver.status,
        faculty_comment=ver.faculty_comment,
        submitted_at=ver.submitted_at,
        reviewed_at=ver.reviewed_at,
    )


@app.get(
    "/experiments/{experiment_id}/versions",
    response_model=list[SubmissionVersionOut],
)
def list_experiment_versions(
    experiment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List submission versions for an experiment (students: own only; faculty: all)."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )

    query = (
        db.query(SubmissionVersion, Experiment, User)
        .join(Experiment, SubmissionVersion.experiment_id == Experiment.id)
        .join(User, SubmissionVersion.student_id == User.id)
        .filter(SubmissionVersion.experiment_id == exp.id)
    )
    if current_user.role == "student":
        if not _can_student_access_experiment(db, current_user.id, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this experiment",
            )
        query = query.filter(SubmissionVersion.student_id == current_user.id)
    elif current_user.role == "faculty":
        if not _can_faculty_access_experiment(db, current_user.id, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this experiment's lab and batch",
            )
        allowed_student_ids = _get_faculty_student_ids(db, current_user.id)
        if not allowed_student_ids:
            return []
        query = query.filter(SubmissionVersion.student_id.in_(allowed_student_ids))
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student or faculty access required",
        )

    rows = query.order_by(
        SubmissionVersion.student_id.asc(),
        SubmissionVersion.version_number.desc(),
    ).all()
    return [_to_version_out(ver, e, stu) for ver, e, stu in rows]


@app.get(
    "/submissions/{submission_id}/versions",
    response_model=list[SubmissionVersionOut],
)
def list_submission_versions(
    submission_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all saved versions of one submission (students: own only; faculty: assigned batches)."""
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found",
        )
    exp = db.query(Experiment).filter(Experiment.id == sub.experiment_id).first()
    if current_user.role == "student":
        if sub.student_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only view versions of your own submissions",
            )
        if exp is None or not _can_student_access_experiment(db, current_user.id, exp):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this experiment",
            )
    elif current_user.role == "faculty":
        if (
            sub.student_id not in _get_faculty_student_ids(db, current_user.id)
            or exp is None
            or not _can_faculty_access_experiment(db, current_user.id, exp)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only view versions from students in your assigned labs and batches",
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student or faculty access required",
        )

    rows = (
        db.query(SubmissionVersion, Experiment, User)
        .join(Experiment, SubmissionVersion.experiment_id == Experiment.id)
        .join(User, SubmissionVersion.student_id == User.id)
        .filter(SubmissionVersion.submission_id == sub.id)
        .order_by(SubmissionVersion.version_number.desc())
        .all()
    )
    return [_to_version_out(ver, exp, stu) for ver, exp, stu in rows]


# --- Record PDF (Milestone 4) ---


def _build_student_record_pdf_response(
    student: User,
    db: Session,
    allowed_pairs: Optional[set[tuple[int, int]]] = None,
    lab_id: Optional[int] = None,
) -> Response:
    """Build and return the A4 lab record PDF response for a specific student."""
    student_batch_ids = _get_student_batch_ids(db, student.id)
    student_lab_ids = _get_student_lab_ids(db, student.id)
    active_lab_ids = _get_active_lab_ids(db)
    allowed_labs = {l for l, _ in allowed_pairs} if allowed_pairs is not None else None

    def _in_scope(exp: Experiment) -> bool:
        return (
            exp.lab_id is not None
            and exp.lab_id in active_lab_ids
            and (
                (
                    exp.batch_id is None
                    and exp.lab_id in student_lab_ids
                    and (allowed_labs is None or exp.lab_id in allowed_labs)
                )
                or (
                    exp.batch_id is not None
                    and exp.batch_id in student_batch_ids
                    and (allowed_pairs is None or (exp.lab_id, exp.batch_id) in allowed_pairs)
                )
            )
        )

    all_rows = (
        db.query(Submission, Experiment)
        .join(Experiment, Submission.experiment_id == Experiment.id)
        .filter(
            Submission.student_id == student.id,
            Submission.status == "approved",
        )
        .order_by(Experiment.number.asc())
        .all()
    )
    # Exclude legacy unscoped experiments and anything outside the caller's scope
    rows = [(sub, exp) for sub, exp in all_rows if _in_scope(exp)]
    if lab_id is not None:
        rows = [(sub, exp) for sub, exp in rows if exp.lab_id == lab_id]

    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one approved experiment is required to download your record.",
        )

    target_lab_id = lab_id if lab_id is not None else rows[0][1].lab_id
    rows = [(sub, exp) for sub, exp in rows if exp.lab_id == target_lab_id]

    # Require ALL unlocked (or already approved) experiments in the student's section to be approved
    approved_exp_ids = {exp.id for _, exp in rows}
    lab_exps = [
        exp
        for exp in db.query(Experiment)
        .filter(Experiment.lab_id == target_lab_id)
        .order_by(Experiment.number.asc())
        .all()
        if _in_scope(exp)
        and (
            exp.id in approved_exp_ids
            or _is_experiment_unlocked_for_student(db, student.id, exp)
        )
    ]
    if any(exp.id not in approved_exp_ids for exp in lab_exps):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="All experiments in the lab must be approved before downloading your record.",
        )

    missing_dates = [
        f"Exp {exp.number}" for _, exp in rows if exp.experiment_date is None
    ]
    if missing_dates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot download record because experiment date is missing for: "
                + ", ".join(missing_dates)
                + ". Ask faculty to set the date."
            ),
        )

    approved_items = []
    for sub, exp in rows:
        # Use the latest approved version from history (fallback to active row if missing)
        latest_approved = (
            db.query(SubmissionVersion)
            .filter(
                SubmissionVersion.submission_id == sub.id,
                SubmissionVersion.status == "approved",
            )
            .order_by(SubmissionVersion.version_number.desc())
            .first()
        )
        source = latest_approved if latest_approved is not None else sub
        approved_items.append(
            {
                "number": exp.number,
                "title": exp.title,
                "aim": exp.aim,
                "description": exp.description,
                "algorithm": exp.algorithm,
                "code": source.code,
                "output": source.output,
                "stderr": source.stderr,
                "result": source.result,
                "experiment_date": exp.experiment_date,
            }
        )
    target_lab = db.query(Lab).filter(Lab.id == target_lab_id).first()
    pdf_kwargs = {}
    if target_lab is not None:
        pdf_kwargs["lab_name"] = target_lab.name
        pdf_kwargs["semester"] = target_lab.semester
    pdf_bytes = build_record_pdf(
        student_name=student.name,
        reg_no=student.reg_no,
        approved_items=approved_items,
        **pdf_kwargs,
    )
    safe_reg = re.sub(r"[^A-Za-z0-9_-]+", "_", student.reg_no).strip("_") or "student"
    filename = f"lab_record_{safe_reg}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/record/pdf")
def download_record_pdf(
    lab_id: Optional[int] = Query(default=None, ge=1),
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Generate and return the logged-in student's A4 lab record PDF."""
    return _build_student_record_pdf_response(student, db, lab_id=lab_id)


@app.get("/students/{student_id}/record/pdf")
def download_student_record_pdf(
    student_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download a student's record PDF (self for student, assigned faculty only)."""
    target = db.query(User).filter(User.id == student_id, User.role == "student").first()
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found",
        )

    if current_user.role == "student":
        if current_user.id != target.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only download your own record",
            )
    elif current_user.role == "faculty":
        if target.id not in _get_faculty_student_ids(db, current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only access records for students in your assigned batches",
            )
        return _build_student_record_pdf_response(
            target,
            db,
            allowed_pairs=_get_faculty_lab_batch_pairs(db, current_user.id),
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student or faculty access required",
        )

    return _build_student_record_pdf_response(target, db)


# --- Admin & Classroom Management (Milestone 2A) ---


def _to_assignment_out(
    assignment: FacultyAssignment,
    faculty: User,
    lab: Lab,
    batch: Batch,
) -> FacultyAssignmentOut:
    return FacultyAssignmentOut(
        id=assignment.id,
        faculty_id=assignment.faculty_id,
        faculty_name=faculty.name,
        faculty_reg_no=faculty.reg_no,
        lab_id=assignment.lab_id,
        lab_code=lab.code,
        lab_name=lab.name,
        batch_id=assignment.batch_id,
        batch_name=batch.name,
        academic_year=batch.academic_year,
        is_active=assignment.is_active,
        assigned_at=assignment.assigned_at,
    )


@app.get("/admin/users", response_model=list[UserOut])
def admin_list_users(
    role: Optional[str] = Query(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List users (optionally filtered by role) for admin management."""
    query = db.query(User)
    if role is not None:
        if role not in ("admin", "faculty", "student"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid role filter. Use admin, faculty, or student.",
            )
        query = query.filter(User.role == role)
    return query.order_by(User.role.asc(), User.reg_no.asc()).all()


# Labs CRUD


@app.post("/admin/labs", response_model=LabOut, status_code=status.HTTP_201_CREATED)
def admin_create_lab(
    payload: LabCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create a new lab subject (admin only)."""
    code = payload.code.strip().upper()
    if db.query(Lab).filter(Lab.code == code).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Lab code '{code}' already exists",
        )
    lab = Lab(
        code=code,
        name=payload.name.strip(),
        branch=payload.branch.strip(),
        year=payload.year.strip(),
        semester=payload.semester.strip(),
        academic_year=payload.academic_year.strip(),
    )
    db.add(lab)
    db.commit()
    db.refresh(lab)
    return lab


@app.get("/admin/labs", response_model=list[LabOut])
def admin_list_labs(
    active_only: bool = Query(default=False),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all labs (admin only)."""
    query = db.query(Lab)
    if active_only:
        query = query.filter(Lab.is_active.is_(True))
    return query.order_by(Lab.code.asc()).all()


@app.get("/admin/labs/{lab_id}", response_model=LabOut)
def admin_get_lab(
    lab_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Fetch a single lab by id (admin only)."""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab not found")
    return lab


@app.patch("/admin/labs/{lab_id}", response_model=LabOut)
def admin_update_lab(
    lab_id: int,
    payload: LabUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update a lab's details or active state (admin only)."""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab not found")

    if payload.code is not None:
        new_code = payload.code.strip().upper()
        conflict = db.query(Lab).filter(Lab.code == new_code, Lab.id != lab.id).first()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Lab code '{new_code}' already exists",
            )
        lab.code = new_code
    if payload.name is not None:
        lab.name = payload.name.strip()
    if payload.branch is not None:
        lab.branch = payload.branch.strip()
    if payload.year is not None:
        lab.year = payload.year.strip()
    if payload.semester is not None:
        lab.semester = payload.semester.strip()
    if payload.academic_year is not None:
        lab.academic_year = payload.academic_year.strip()
    if payload.is_active is not None:
        lab.is_active = payload.is_active

    db.commit()
    db.refresh(lab)
    return lab


@app.delete("/admin/labs/{lab_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_lab(
    lab_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a lab if no faculty assignments reference it (admin only)."""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab not found")

    has_assignments = (
        db.query(FacultyAssignment).filter(FacultyAssignment.lab_id == lab.id).first()
        is not None
    )
    has_experiments = (
        db.query(Experiment).filter(Experiment.lab_id == lab.id).first() is not None
    )
    if has_assignments or has_experiments:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete lab with existing assignments or experiments. Deactivate it instead.",
        )

    db.delete(lab)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Batches / Sections CRUD


@app.post("/admin/batches", response_model=BatchOut, status_code=status.HTTP_201_CREATED)
def admin_create_batch(
    payload: BatchCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create a new batch/section (admin only)."""
    name = payload.name.strip()
    academic_year = payload.academic_year.strip()
    existing = (
        db.query(Batch)
        .filter(Batch.name == name, Batch.academic_year == academic_year)
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Batch '{name}' already exists for academic year '{academic_year}'",
        )
    batch = Batch(
        name=name,
        branch=payload.branch.strip(),
        year=payload.year.strip(),
        semester=payload.semester.strip(),
        academic_year=academic_year,
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return batch


@app.get("/admin/batches", response_model=list[BatchOut])
def admin_list_batches(
    active_only: bool = Query(default=False),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all batches/sections (admin only)."""
    query = db.query(Batch)
    if active_only:
        query = query.filter(Batch.is_active.is_(True))
    return query.order_by(Batch.academic_year.desc(), Batch.name.asc()).all()


@app.get("/admin/batches/{batch_id}", response_model=BatchOut)
def admin_get_batch(
    batch_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Fetch a single batch/section by id (admin only)."""
    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    return batch


@app.patch("/admin/batches/{batch_id}", response_model=BatchOut)
def admin_update_batch(
    batch_id: int,
    payload: BatchUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update a batch/section's details or active state (admin only)."""
    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")

    new_name = payload.name.strip() if payload.name is not None else batch.name
    new_year = (
        payload.academic_year.strip()
        if payload.academic_year is not None
        else batch.academic_year
    )
    conflict = (
        db.query(Batch)
        .filter(
            Batch.name == new_name,
            Batch.academic_year == new_year,
            Batch.id != batch.id,
        )
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Batch '{new_name}' already exists for academic year '{new_year}'",
        )

    batch.name = new_name
    batch.academic_year = new_year
    if payload.branch is not None:
        batch.branch = payload.branch.strip()
    if payload.year is not None:
        batch.year = payload.year.strip()
    if payload.semester is not None:
        batch.semester = payload.semester.strip()
    if payload.is_active is not None:
        batch.is_active = payload.is_active

    db.commit()
    db.refresh(batch)
    return batch


@app.delete("/admin/batches/{batch_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_batch(
    batch_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a batch if no faculty assignments reference it (admin only)."""
    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")

    has_assignments = (
        db.query(FacultyAssignment).filter(FacultyAssignment.batch_id == batch.id).first()
        is not None
    )
    has_enrollments = (
        db.query(StudentEnrollment).filter(StudentEnrollment.batch_id == batch.id).first()
        is not None
    )
    has_experiments = (
        db.query(Experiment).filter(Experiment.batch_id == batch.id).first() is not None
    )
    if has_assignments or has_enrollments or has_experiments:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete batch with existing assignments, enrollments, or experiments. Deactivate it instead.",
        )

    db.delete(batch)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Faculty Assignments CRUD


def _validate_assignment_refs(
    db: Session,
    faculty_id: int,
    lab_id: int,
    batch_id: int,
) -> tuple[User, Lab, Batch]:
    """Validate that faculty user, lab, and batch exist and can be assigned."""
    faculty = db.query(User).filter(User.id == faculty_id).first()
    if faculty is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Faculty user not found",
        )
    if faculty.role != "faculty":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assigned user must have the faculty role",
        )

    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if lab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab not found")
    if not lab.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot assign an inactive lab",
        )

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    if not batch.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot assign an inactive batch",
        )

    return faculty, lab, batch


@app.post(
    "/admin/assignments",
    response_model=FacultyAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def admin_create_assignment(
    payload: FacultyAssignmentCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Assign a faculty member to a lab and batch (admin only)."""
    faculty, lab, batch = _validate_assignment_refs(
        db,
        payload.faculty_id,
        payload.lab_id,
        payload.batch_id,
    )
    existing = (
        db.query(FacultyAssignment)
        .filter(
            FacultyAssignment.faculty_id == faculty.id,
            FacultyAssignment.lab_id == lab.id,
            FacultyAssignment.batch_id == batch.id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This faculty assignment already exists",
        )

    assignment = FacultyAssignment(
        faculty_id=faculty.id,
        lab_id=lab.id,
        batch_id=batch.id,
    )
    db.add(assignment)
    db.commit()
    db.refresh(assignment)
    return _to_assignment_out(assignment, faculty, lab, batch)


@app.get("/admin/assignments", response_model=list[FacultyAssignmentOut])
def admin_list_assignments(
    faculty_id: Optional[int] = Query(default=None),
    lab_id: Optional[int] = Query(default=None),
    batch_id: Optional[int] = Query(default=None),
    active_only: bool = Query(default=False),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List faculty assignments with optional filters (admin only)."""
    query = (
        db.query(FacultyAssignment, User, Lab, Batch)
        .join(User, FacultyAssignment.faculty_id == User.id)
        .join(Lab, FacultyAssignment.lab_id == Lab.id)
        .join(Batch, FacultyAssignment.batch_id == Batch.id)
    )
    if faculty_id is not None:
        query = query.filter(FacultyAssignment.faculty_id == faculty_id)
    if lab_id is not None:
        query = query.filter(FacultyAssignment.lab_id == lab_id)
    if batch_id is not None:
        query = query.filter(FacultyAssignment.batch_id == batch_id)
    if active_only:
        query = query.filter(FacultyAssignment.is_active.is_(True))

    rows = query.order_by(FacultyAssignment.assigned_at.desc()).all()
    return [_to_assignment_out(a, f, l, b) for a, f, l, b in rows]


@app.patch("/admin/assignments/{assignment_id}", response_model=FacultyAssignmentOut)
def admin_update_assignment(
    assignment_id: int,
    payload: FacultyAssignmentUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update a faculty assignment or toggle active status (admin only)."""
    assignment = (
        db.query(FacultyAssignment)
        .filter(FacultyAssignment.id == assignment_id)
        .first()
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Faculty assignment not found",
        )

    new_faculty_id = (
        payload.faculty_id if payload.faculty_id is not None else assignment.faculty_id
    )
    new_lab_id = payload.lab_id if payload.lab_id is not None else assignment.lab_id
    new_batch_id = (
        payload.batch_id if payload.batch_id is not None else assignment.batch_id
    )

    faculty, lab, batch = _validate_assignment_refs(
        db,
        new_faculty_id,
        new_lab_id,
        new_batch_id,
    )
    conflict = (
        db.query(FacultyAssignment)
        .filter(
            FacultyAssignment.faculty_id == faculty.id,
            FacultyAssignment.lab_id == lab.id,
            FacultyAssignment.batch_id == batch.id,
            FacultyAssignment.id != assignment.id,
        )
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This faculty assignment already exists",
        )

    assignment.faculty_id = faculty.id
    assignment.lab_id = lab.id
    assignment.batch_id = batch.id
    if payload.is_active is not None:
        assignment.is_active = payload.is_active

    db.commit()
    db.refresh(assignment)
    return _to_assignment_out(assignment, faculty, lab, batch)


@app.delete("/admin/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_assignment(
    assignment_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Remove a faculty assignment (admin only)."""
    assignment = (
        db.query(FacultyAssignment)
        .filter(FacultyAssignment.id == assignment_id)
        .first()
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Faculty assignment not found",
        )
    db.delete(assignment)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Student Enrollments CRUD


def _to_enrollment_out(
    enrollment: StudentEnrollment,
    student: User,
    batch: Batch,
) -> StudentEnrollmentOut:
    return StudentEnrollmentOut(
        id=enrollment.id,
        student_id=enrollment.student_id,
        student_name=student.name,
        student_reg_no=student.reg_no,
        batch_id=enrollment.batch_id,
        batch_name=batch.name,
        academic_year=batch.academic_year,
        is_active=enrollment.is_active,
        enrolled_at=enrollment.enrolled_at,
    )


def _validate_enrollment_refs(
    db: Session,
    student_id: int,
    batch_id: int,
) -> tuple[User, Batch]:
    student = db.query(User).filter(User.id == student_id).first()
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student user not found",
        )
    if student.role != "student":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enrolled user must have the student role",
        )

    batch = db.query(Batch).filter(Batch.id == batch_id).first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Batch not found")
    if not batch.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot enroll a student in an inactive batch",
        )

    return student, batch


@app.post(
    "/admin/enrollments",
    response_model=StudentEnrollmentOut,
    status_code=status.HTTP_201_CREATED,
)
def admin_create_enrollment(
    payload: StudentEnrollmentCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Enroll a student in a batch/section (admin only)."""
    student, batch = _validate_enrollment_refs(db, payload.student_id, payload.batch_id)
    existing = (
        db.query(StudentEnrollment)
        .filter(
            StudentEnrollment.student_id == student.id,
            StudentEnrollment.batch_id == batch.id,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student is already enrolled in this batch",
        )

    enrollment = StudentEnrollment(student_id=student.id, batch_id=batch.id)
    db.add(enrollment)
    db.commit()
    db.refresh(enrollment)
    return _to_enrollment_out(enrollment, student, batch)


@app.get("/admin/enrollments", response_model=list[StudentEnrollmentOut])
def admin_list_enrollments(
    student_id: Optional[int] = Query(default=None),
    batch_id: Optional[int] = Query(default=None),
    active_only: bool = Query(default=False),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List student enrollments with optional filters (admin only)."""
    query = (
        db.query(StudentEnrollment, User, Batch)
        .join(User, StudentEnrollment.student_id == User.id)
        .join(Batch, StudentEnrollment.batch_id == Batch.id)
    )
    if student_id is not None:
        query = query.filter(StudentEnrollment.student_id == student_id)
    if batch_id is not None:
        query = query.filter(StudentEnrollment.batch_id == batch_id)
    if active_only:
        query = query.filter(StudentEnrollment.is_active.is_(True))

    rows = query.order_by(StudentEnrollment.enrolled_at.desc()).all()
    return [_to_enrollment_out(e, s, b) for e, s, b in rows]


@app.patch("/admin/enrollments/{enrollment_id}", response_model=StudentEnrollmentOut)
def admin_update_enrollment(
    enrollment_id: int,
    payload: StudentEnrollmentUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update a student enrollment's batch or active status (admin only)."""
    enrollment = (
        db.query(StudentEnrollment)
        .filter(StudentEnrollment.id == enrollment_id)
        .first()
    )
    if enrollment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student enrollment not found",
        )

    new_batch_id = (
        payload.batch_id if payload.batch_id is not None else enrollment.batch_id
    )
    student, batch = _validate_enrollment_refs(db, enrollment.student_id, new_batch_id)

    conflict = (
        db.query(StudentEnrollment)
        .filter(
            StudentEnrollment.student_id == enrollment.student_id,
            StudentEnrollment.batch_id == new_batch_id,
            StudentEnrollment.id != enrollment.id,
        )
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student is already enrolled in this batch",
        )

    enrollment.batch_id = new_batch_id
    if payload.is_active is not None:
        enrollment.is_active = payload.is_active

    db.commit()
    db.refresh(enrollment)
    return _to_enrollment_out(enrollment, student, batch)


@app.delete("/admin/enrollments/{enrollment_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_enrollment(
    enrollment_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Remove a student enrollment (admin only)."""
    enrollment = (
        db.query(StudentEnrollment)
        .filter(StudentEnrollment.id == enrollment_id)
        .first()
    )
    if enrollment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student enrollment not found",
        )
    db.delete(enrollment)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.patch("/admin/experiments/{experiment_id}/scope", response_model=ExperimentDetailOut)
def admin_update_experiment_scope(
    experiment_id: int,
    payload: ExperimentScopeUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Assign or migrate an experiment to an active (lab, batch) (admin only)."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )
    _validate_experiment_scope(db, payload.lab_id, payload.batch_id)

    exp.lab_id = payload.lab_id
    exp.batch_id = payload.batch_id
    db.commit()
    db.refresh(exp)
    return ExperimentDetailOut(
        id=exp.id,
        number=exp.number,
        title=exp.title,
        aim=exp.aim,
        description=exp.description,
        algorithm=exp.algorithm,
        experiment_date=exp.experiment_date,
        lab_id=exp.lab_id,
        batch_id=exp.batch_id,
        created_at=exp.created_at,
        my_submission=None,
    )


# --- Admin Student Roster Import (Milestone 2D) ---


async def _handle_roster_upload(
    file: UploadFile,
    batch_id: Optional[int],
    db: Session,
    commit: bool,
) -> dict:
    content = await file.read()
    try:
        return process_roster(
            db=db,
            filename=file.filename or "",
            content=content,
            default_batch_id=batch_id,
            commit=commit,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@app.post("/admin/roster/preview", response_model=RosterImportResponse)
async def admin_preview_roster(
    file: UploadFile = File(...),
    batch_id: Optional[int] = Form(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Validate and preview a CSV/XLSX student roster without modifying the database."""
    return await _handle_roster_upload(file, batch_id, db, commit=False)


@app.post("/admin/roster/import", response_model=RosterImportResponse)
async def admin_import_roster(
    file: UploadFile = File(...),
    batch_id: Optional[int] = Form(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Import valid students from a CSV/XLSX roster and optionally enroll them in batches."""
    return await _handle_roster_upload(file, batch_id, db, commit=True)


# --- Admin Faculty Allocation PDF Import (Milestone 2E) ---


@app.post("/admin/allocations/pdf/preview", response_model=AllocationPdfPreviewResponse)
async def admin_preview_allocation_pdf(
    file: UploadFile = File(...),
    lab_id: int = Form(..., ge=1),
    batch_id: int = Form(..., ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Extract and preview student-to-faculty mappings from a PDF without modifying the DB."""
    content = await file.read()
    try:
        return preview_allocation_pdf(
            db=db,
            filename=file.filename or "",
            content=content,
            lab_id=lab_id,
            batch_id=batch_id,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@app.post("/admin/allocations/pdf/apply", response_model=AllocationPdfApplyResponse)
def admin_apply_allocation_pdf(
    payload: AllocationPdfApplyRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Apply confirmed student-to-faculty mappings using existing assignment/enrollment models."""
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit admin confirmation (confirm=true) is required before applying mappings.",
        )
    try:
        return apply_allocation_mappings(
            db=db,
            lab_id=payload.lab_id,
            batch_id=payload.batch_id,
            mappings=[(m.student_id, m.faculty_id) for m in payload.mappings],
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


# --- Slice 3: Experiment Unlocks, Timetable & Holidays ---


@app.put("/experiments/{experiment_id}/unlock")
def set_experiment_unlock(
    experiment_id: int,
    payload: ExperimentUnlockUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lock or unlock an experiment for a specific batch (faculty or admin)."""
    if current_user.role not in ("faculty", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Faculty or admin access required",
        )
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experiment not found")
    if current_user.role == "faculty":
        if (exp.lab_id, payload.batch_id) not in _get_faculty_lab_batch_pairs(db, current_user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to this lab and batch",
            )
    row = (
        db.query(ExperimentUnlock)
        .filter(
            ExperimentUnlock.experiment_id == experiment_id,
            ExperimentUnlock.batch_id == payload.batch_id,
        )
        .first()
    )
    if row is None:
        row = ExperimentUnlock(
            experiment_id=experiment_id,
            batch_id=payload.batch_id,
            is_unlocked=payload.is_unlocked,
            unlocked_by=current_user.id,
        )
        db.add(row)
    else:
        row.is_unlocked = payload.is_unlocked
        row.unlocked_by = current_user.id
    db.commit()
    return {
        "experiment_id": experiment_id,
        "batch_id": payload.batch_id,
        "is_unlocked": row.is_unlocked,
    }


@app.get("/admin/timetable", response_model=list[TimetableSlotOut])
def admin_list_timetable(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all timetable slots (admin only)."""
    return db.query(TimetableSlot).order_by(TimetableSlot.day_of_week.asc(), TimetableSlot.start_time.asc()).all()


@app.post("/admin/timetable", response_model=TimetableSlotOut, status_code=status.HTTP_201_CREATED)
def admin_create_timetable_slot(
    payload: TimetableSlotCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create a weekly timetable slot for a lab and batch (admin only)."""
    _validate_experiment_scope(db, payload.lab_id, payload.batch_id)
    if payload.end_time <= payload.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_time must be after start_time",
        )
    slot = TimetableSlot(
        lab_id=payload.lab_id,
        batch_id=payload.batch_id,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        is_active=True,
    )
    db.add(slot)
    db.commit()
    db.refresh(slot)
    return slot


@app.get("/admin/holidays", response_model=list[HolidayOut])
def admin_list_holidays(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all configured holidays (admin only)."""
    return db.query(Holiday).order_by(Holiday.holiday_date.asc()).all()


@app.post("/admin/holidays", response_model=HolidayOut, status_code=status.HTTP_201_CREATED)
def admin_create_holiday(
    payload: HolidayCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create a holiday date (admin only)."""
    existing = db.query(Holiday).filter(Holiday.holiday_date == payload.holiday_date).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Holiday already exists for this date",
        )
    row = Holiday(holiday_date=payload.holiday_date, name=payload.name.strip())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# --- Slice 4: Faculty Sections, Students, Rescheduling & File-Based Experiments ---


@app.post(
    "/experiments/from-file",
    response_model=ExperimentDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_experiment_from_file(
    number: int = Form(..., ge=1),
    title: str = Form(..., min_length=1, max_length=200),
    aim: str = Form(..., min_length=1, max_length=2000),
    description: str = Form(..., min_length=1, max_length=10000),
    algorithm: str = Form(..., min_length=1, max_length=20000),
    experiment_date: Optional[date] = Form(default=None),
    lab_id: Optional[int] = Form(default=None, ge=1),
    batch_id: Optional[int] = Form(default=None, ge=1),
    file: UploadFile = File(...),
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Create an experiment from an uploaded reference file while faculty writes aim, description, and algorithm."""
    raw = await file.read(1024 * 100 + 1)
    if len(raw) > 1024 * 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be 100 KB or smaller.",
        )
    if not raw.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be UTF-8 text (.txt, .md, .py).",
        ) from exc

    payload = ExperimentCreate(
        number=number,
        title=title,
        aim=aim,
        description=description,
        algorithm=algorithm,
        experiment_date=experiment_date,
        lab_id=lab_id,
        batch_id=batch_id,
    )
    return create_experiment(payload=payload, faculty=faculty, db=db)


@app.get("/faculty/sections", response_model=list[FacultySectionOut])
def faculty_list_sections(
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Return the faculty member's assigned lab/batch sections plus active today substitutes."""
    assigned_rows = (
        db.query(FacultyAssignment, Lab, Batch)
        .join(Lab, FacultyAssignment.lab_id == Lab.id)
        .join(Batch, FacultyAssignment.batch_id == Batch.id)
        .filter(
            FacultyAssignment.faculty_id == faculty.id,
            FacultyAssignment.is_active.is_(True),
            Lab.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .order_by(Lab.code.asc(), Batch.name.asc())
        .all()
    )
    items: dict[tuple[int, int], FacultySectionOut] = {}
    for _, lab, batch in assigned_rows:
        items[(lab.id, batch.id)] = FacultySectionOut(
            lab_id=lab.id,
            lab_code=lab.code,
            lab_name=lab.name,
            batch_id=batch.id,
            batch_name=batch.name,
            is_substitute=False,
        )

    today = datetime.now().date()
    sub_rows = (
        db.query(SessionOverride, Lab, Batch)
        .join(Lab, SessionOverride.lab_id == Lab.id)
        .join(Batch, SessionOverride.batch_id == Batch.id)
        .filter(
            SessionOverride.substitute_faculty_id == faculty.id,
            SessionOverride.override_date == today,
            SessionOverride.override_type != "cancelled",
            Lab.is_active.is_(True),
            Batch.is_active.is_(True),
        )
        .all()
    )
    for _, lab, batch in sub_rows:
        items.setdefault(
            (lab.id, batch.id),
            FacultySectionOut(
                lab_id=lab.id,
                lab_code=lab.code,
                lab_name=lab.name,
                batch_id=batch.id,
                batch_name=batch.name,
                is_substitute=True,
            ),
        )
    return list(items.values())


@app.get("/faculty/students", response_model=list[FacultyStudentOut])
def faculty_list_students(
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """List students in the faculty member's assigned/substitute sections with progress counts."""
    allowed_pairs = _get_faculty_lab_batch_pairs(db, faculty.id)
    allowed_lab_ids = _get_faculty_lab_ids(db, faculty.id)
    allowed_batch_ids = {b for _, b in allowed_pairs}
    if not allowed_batch_ids:
        return []

    enroll_rows = (
        db.query(StudentEnrollment, User, Batch)
        .join(User, StudentEnrollment.student_id == User.id)
        .join(Batch, StudentEnrollment.batch_id == Batch.id)
        .filter(
            StudentEnrollment.batch_id.in_(allowed_batch_ids),
            StudentEnrollment.is_active.is_(True),
            Batch.is_active.is_(True),
            User.role == "student",
        )
        .order_by(User.reg_no.asc())
        .all()
    )
    students_by_id: dict[int, User] = {}
    batches_by_student: dict[int, list[str]] = {}
    for _, stu, batch in enroll_rows:
        students_by_id[stu.id] = stu
        bnames = batches_by_student.setdefault(stu.id, [])
        if batch.name not in bnames:
            bnames.append(batch.name)

    if not students_by_id:
        return []

    visible_exps = [
        exp
        for exp in db.query(Experiment).all()
        if exp.lab_id is not None
        and (
            (exp.batch_id is None and exp.lab_id in allowed_lab_ids)
            or (exp.batch_id is not None and (exp.lab_id, exp.batch_id) in allowed_pairs)
        )
    ]
    visible_exp_ids = {exp.id for exp in visible_exps}
    total_experiments = len(visible_exp_ids)

    subs = (
        db.query(Submission)
        .filter(
            Submission.student_id.in_(list(students_by_id.keys())),
            Submission.experiment_id.in_(list(visible_exp_ids)) if visible_exp_ids else False,
        )
        .all()
    )
    submitted_counts: dict[int, int] = {}
    approved_counts: dict[int, int] = {}
    for sub in subs:
        submitted_counts[sub.student_id] = submitted_counts.get(sub.student_id, 0) + 1
        if sub.status == "approved":
            approved_counts[sub.student_id] = approved_counts.get(sub.student_id, 0) + 1

    return [
        FacultyStudentOut(
            id=stu.id,
            name=stu.name,
            reg_no=stu.reg_no,
            email=stu.email,
            batch_names=batches_by_student.get(stu.id, []),
            submitted_count=submitted_counts.get(stu.id, 0),
            approved_count=approved_counts.get(stu.id, 0),
            total_experiments=total_experiments,
        )
        for stu in students_by_id.values()
    ]


@app.get("/faculty/reschedules", response_model=list[SessionOverrideOut])
def faculty_list_reschedules(
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """List session overrides/reschedules for the faculty member's assigned sections."""
    pairs = _get_faculty_lab_batch_pairs(db, faculty.id)
    if not pairs:
        return []
    rows = (
        db.query(SessionOverride)
        .order_by(SessionOverride.override_date.desc(), SessionOverride.start_time.asc())
        .all()
    )
    return [row for row in rows if (row.lab_id, row.batch_id) in pairs]


@app.post("/faculty/reschedules", response_model=SessionOverrideOut, status_code=status.HTTP_201_CREATED)
def faculty_create_reschedule(
    payload: FacultyRescheduleCreate,
    faculty: User = Depends(require_faculty),
    db: Session = Depends(get_db),
):
    """Reschedule a lab session for a holiday or makeup (faculty only, own sections)."""
    _validate_experiment_scope(db, payload.lab_id, payload.batch_id)
    if (payload.lab_id, payload.batch_id) not in _get_faculty_lab_batch_pairs(db, faculty.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only reschedule sessions for your assigned sections",
        )
    if payload.end_time <= payload.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_time must be after start_time",
        )
    row = SessionOverride(
        lab_id=payload.lab_id,
        batch_id=payload.batch_id,
        override_date=payload.override_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        override_type=payload.override_type,
        note=payload.note.strip(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# --- Slice 5: Admin User Create, Substitutes, Assignment Import, Progress & Activity Log ---


@app.post("/admin/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def admin_create_user(
    payload: AdminUserCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create an individual student or faculty user (admin only)."""
    import secrets

    reg_no = payload.reg_no.strip().upper()
    if db.query(User).filter(func.lower(User.reg_no) == reg_no.lower()).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"User '{reg_no}' already exists",
        )
    email = payload.email.strip().lower() if payload.email else None
    if email and db.query(User).filter(func.lower(User.email) == email).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Email '{email}' is already in use",
        )
    phone = normalize_phone(payload.phone) if payload.phone else None
    raw_pw = payload.initial_password or secrets.token_urlsafe(16)
    user = User(
        name=payload.name.strip(),
        reg_no=reg_no,
        role=payload.role,
        email=email,
        phone=phone,
        password_hash=hash_password(raw_pw),
        is_activated=payload.role == "faculty" or bool(payload.initial_password),
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.delete("/admin/timetable/{slot_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_timetable_slot(
    slot_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a timetable slot (admin only)."""
    slot = db.query(TimetableSlot).filter(TimetableSlot.id == slot_id).first()
    if slot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Timetable slot not found")
    db.delete(slot)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.delete("/admin/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_holiday(
    holiday_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a holiday date (admin only)."""
    row = db.query(Holiday).filter(Holiday.id == holiday_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holiday not found")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/admin/substitutes", response_model=list[SessionOverrideOut])
def admin_list_substitutes(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List substitute faculty session overrides (admin only)."""
    return (
        db.query(SessionOverride)
        .filter(SessionOverride.substitute_faculty_id.is_not(None))
        .order_by(SessionOverride.override_date.desc(), SessionOverride.start_time.asc())
        .all()
    )


@app.post("/admin/substitutes", response_model=SessionOverrideOut, status_code=status.HTTP_201_CREATED)
def admin_create_substitute(
    payload: AdminSubstituteCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Assign a substitute faculty member for a specific lab/batch/date/time (admin only)."""
    _validate_experiment_scope(db, payload.lab_id, payload.batch_id)
    fac = db.query(User).filter(User.id == payload.substitute_faculty_id, User.role == "faculty").first()
    if fac is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Substitute faculty not found")
    if payload.end_time <= payload.start_time:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="end_time must be after start_time")
    row = SessionOverride(
        lab_id=payload.lab_id,
        batch_id=payload.batch_id,
        override_date=payload.override_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        override_type="rescheduled",
        substitute_faculty_id=fac.id,
        note=payload.note.strip() or f"Substitute: {fac.name}",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@app.delete("/admin/substitutes/{override_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_substitute(
    override_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a substitute session override (admin only)."""
    row = db.query(SessionOverride).filter(SessionOverride.id == override_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Substitute override not found")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/admin/assignments/import", response_model=AdminAssignmentImportOut)
async def admin_import_assignments_file(
    file: UploadFile = File(...),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Import faculty-lab-batch assignments from CSV or XLSX (columns: faculty_reg_no/faculty_email, lab_code, batch_name)."""
    import csv
    import io
    from openpyxl import load_workbook

    filename = (file.filename or "").lower()
    raw = await file.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File exceeds 2 MB limit.")

    rows_dict: list[dict[str, str]] = []
    if filename.endswith(".csv"):
        text_data = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text_data))
        for r in reader:
            rows_dict.append({(k or "").strip().lower(): (v or "").strip() for k, v in r.items()})
    elif filename.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return AdminAssignmentImportOut(created=0, skipped=0, failed=0, errors=[])
        headers = [str(h or "").strip().lower() for h in all_rows[0]]
        for vals in all_rows[1:]:
            rows_dict.append({headers[i]: str(vals[i] or "").strip() for i in range(min(len(headers), len(vals)))})
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Upload a .csv or .xlsx file.")

    created = skipped = failed = 0
    errors: list[str] = []
    for idx, row in enumerate(rows_dict, start=2):
        fac_ident = row.get("faculty_email") or row.get("faculty_reg_no") or row.get("faculty") or ""
        lab_code = (row.get("lab_code") or row.get("lab") or "").upper()
        batch_name = row.get("batch_name") or row.get("batch") or row.get("section") or ""
        if not fac_ident or not lab_code or not batch_name:
            failed += 1
            errors.append(f"Row {idx}: missing faculty, lab_code, or batch_name")
            continue
        fac = (
            db.query(User)
            .filter(
                User.role == "faculty",
                or_(func.lower(User.email) == fac_ident.lower(), func.lower(User.reg_no) == fac_ident.lower()),
            )
            .first()
        )
        lab = db.query(Lab).filter(func.upper(Lab.code) == lab_code).first()
        batch = db.query(Batch).filter(func.lower(Batch.name) == batch_name.lower()).first()
        if fac is None or lab is None or batch is None:
            failed += 1
            errors.append(f"Row {idx}: unmatched faculty/lab/batch ({fac_ident}, {lab_code}, {batch_name})")
            continue
        exists = (
            db.query(FacultyAssignment)
            .filter(
                FacultyAssignment.faculty_id == fac.id,
                FacultyAssignment.lab_id == lab.id,
                FacultyAssignment.batch_id == batch.id,
            )
            .first()
        )
        if exists is not None:
            skipped += 1
            continue
        db.add(FacultyAssignment(faculty_id=fac.id, lab_id=lab.id, batch_id=batch.id, is_active=True))
        created += 1

    db.commit()
    return AdminAssignmentImportOut(created=created, skipped=skipped, failed=failed, errors=errors[:30])


@app.get("/admin/progress", response_model=list[AdminProgressRowOut])
def admin_get_progress(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Return submission and approval progress per assigned (lab, batch) section."""
    pairs = (
        db.query(FacultyAssignment.lab_id, FacultyAssignment.batch_id, Lab, Batch)
        .join(Lab, FacultyAssignment.lab_id == Lab.id)
        .join(Batch, FacultyAssignment.batch_id == Batch.id)
        .filter(FacultyAssignment.is_active.is_(True), Lab.is_active.is_(True), Batch.is_active.is_(True))
        .distinct()
        .all()
    )
    seen: dict[tuple[int, int], tuple[Lab, Batch]] = {}
    for l_id, b_id, lab, batch in pairs:
        seen[(l_id, b_id)] = (lab, batch)

    all_exps = db.query(Experiment).all()
    all_enrolls = db.query(StudentEnrollment).filter(StudentEnrollment.is_active.is_(True)).all()
    all_subs = db.query(Submission).all()

    students_by_batch: dict[int, set[int]] = {}
    for e in all_enrolls:
        students_by_batch.setdefault(e.batch_id, set()).add(e.student_id)

    results: list[AdminProgressRowOut] = []
    for (l_id, b_id), (lab, batch) in sorted(seen.items(), key=lambda item: (item[1][0].code, item[1][1].name)):
        stu_ids = students_by_batch.get(b_id, set())
        exp_ids = {
            e.id
            for e in all_exps
            if e.lab_id == l_id and (e.batch_id is None or e.batch_id == b_id)
        }
        sec_subs = [s for s in all_subs if s.student_id in stu_ids and s.experiment_id in exp_ids]
        results.append(
            AdminProgressRowOut(
                lab_id=l_id,
                lab_code=lab.code,
                lab_name=lab.name,
                batch_id=b_id,
                batch_name=batch.name,
                student_count=len(stu_ids),
                experiment_count=len(exp_ids),
                submitted_count=len(sec_subs),
                approved_count=sum(1 for s in sec_subs if s.status == "approved"),
                changes_requested_count=sum(1 for s in sec_subs if s.status == "changes_requested"),
            )
        )
    return results


@app.get("/admin/activity-log", response_model=list[AdminActivityItemOut])
def admin_get_activity_log(
    limit: int = Query(default=50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Return unified recent activity across security events, mark audit logs, and submissions."""
    items: list[AdminActivityItemOut] = []

    for ev in db.query(SecurityEvent).order_by(SecurityEvent.created_at.desc()).limit(limit).all():
        items.append(
            AdminActivityItemOut(
                source="security",
                title=ev.event_type,
                actor=ev.identifier or "system",
                detail=ev.detail or ("success" if ev.success else "failed"),
                created_at=ev.created_at,
            )
        )

    mark_rows = (
        db.query(MarkAuditLog, User)
        .join(User, MarkAuditLog.changed_by == User.id)
        .order_by(MarkAuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    for log, actor in mark_rows:
        items.append(
            AdminActivityItemOut(
                source="marks",
                title="marks_updated",
                actor=actor.name,
                detail=f"Submission #{log.submission_id}: {log.old_marks} -> {log.new_marks} ({log.reason})",
                created_at=log.created_at,
            )
        )

    sub_rows = (
        db.query(Submission, User, Experiment)
        .join(User, Submission.student_id == User.id)
        .join(Experiment, Submission.experiment_id == Experiment.id)
        .order_by(Submission.submitted_at.desc())
        .limit(limit)
        .all()
    )
    for sub, stu, exp in sub_rows:
        items.append(
            AdminActivityItemOut(
                source="submission",
                title=f"submission_{sub.status}",
                actor=f"{stu.reg_no} ({stu.name})",
                detail=f"Exp {exp.number}: {exp.title}",
                created_at=sub.submitted_at,
            )
        )

    items.sort(key=lambda item: item.created_at, reverse=True)
    return items[:limit]
