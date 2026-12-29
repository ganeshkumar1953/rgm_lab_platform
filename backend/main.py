"""FastAPI entry point for auth, Python code runner, experiments, and submissions."""

import re
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from sqlalchemy.orm import Session

from auth import (
    create_access_token,
    get_current_user,
    require_faculty,
    require_student,
    verify_password,
)
from database import Base, SessionLocal, engine, get_db
from models import Experiment, Submission, SubmissionVersion, User, utc_now
from record_pdf import build_record_pdf
from runner import (
    SandboxUnavailableError,
    cleanup_abandoned_containers,
    run_python_code,
)
from schemas import (
    ExperimentCreate,
    ExperimentDateUpdate,
    ExperimentDetailOut,
    ExperimentSummaryOut,
    FacultySubmissionOut,
    LoginRequest,
    RunCodeRequest,
    RunCodeResponse,
    SubmissionCreate,
    SubmissionOut,
    SubmissionReviewRequest,
    SubmissionVersionOut,
    TokenResponse,
    UserOut,
)
from seed import seed_experiments, seed_users


def _migrate_db() -> None:
    """Apply safe, idempotent schema and data updates without losing existing rows."""
    from sqlalchemy import text

    with engine.begin() as conn:
        cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(experiments)"))
        ]
        if "experiment_date" not in cols:
            conn.execute(
                text("ALTER TABLE experiments ADD COLUMN experiment_date DATE")
            )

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
    db = SessionLocal()
    try:
        seed_users(db)
        seed_experiments(db)
    finally:
        db.close()
    yield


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
        submitted_at=sub.submitted_at,
        reviewed_at=sub.reviewed_at,
    )


# --- Authentication ---

# Track failed login attempts per reg_no in memory (5 failures -> 5 min lock)
MAX_FAILED_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 5 * 60
_login_attempts_lock = threading.Lock()
_login_attempts: dict[str, dict[str, float | int]] = {}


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


def _reset_login_lockouts() -> None:
    """Clear in-memory login lockout state (used by tests)."""
    with _login_attempts_lock:
        _login_attempts.clear()


@app.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate a user by reg_no and password and return a JWT."""
    reg_no = payload.reg_no.strip()
    now = time.time()

    with _login_attempts_lock:
        entry = _login_attempts.get(reg_no)
        if entry is not None:
            locked_until = float(entry.get("locked_until", 0.0))
            if locked_until > now:
                remaining = int(locked_until - now + 0.999)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=_format_lock_detail(remaining),
                )
            if locked_until:
                # Lock period expired; start fresh
                _login_attempts.pop(reg_no, None)

    user = db.query(User).filter(User.reg_no == reg_no).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        with _login_attempts_lock:
            entry = _login_attempts.get(reg_no, {"count": 0, "locked_until": 0.0})
            new_count = int(entry["count"]) + 1
            if new_count >= MAX_FAILED_LOGIN_ATTEMPTS:
                _login_attempts[reg_no] = {
                    "count": new_count,
                    "locked_until": now + LOGIN_LOCKOUT_SECONDS,
                }
            else:
                _login_attempts[reg_no] = {"count": new_count, "locked_until": 0.0}
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid registration number or password",
        )

    with _login_attempts_lock:
        _login_attempts.pop(reg_no, None)

    token = create_access_token(user_id=user.id, role=user.role)
    return TokenResponse(access_token=token)


@app.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user's details."""
    return current_user


# --- Code Runner ---


@app.post("/run", response_model=RunCodeResponse)
def run_code(
    payload: RunCodeRequest,
    current_user: User = Depends(get_current_user),
):
    """Run Python code inside the isolated Docker sandbox (15s timeout)."""
    try:
        result = run_python_code(payload.code)
    except SandboxUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    return RunCodeResponse(**result)


# --- Experiments ---


@app.get("/experiments", response_model=list[ExperimentSummaryOut])
def list_experiments(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List experiments. Students see only their own status; faculty see submission counts."""
    experiments = db.query(Experiment).order_by(Experiment.number.asc()).all()
    items: list[ExperimentSummaryOut] = []

    if current_user.role == "student":
        own_subs = (
            db.query(Submission)
            .filter(Submission.student_id == current_user.id)
            .all()
        )
        sub_by_exp = {sub.experiment_id: sub for sub in own_subs}

        for exp in experiments:
            sub = sub_by_exp.get(exp.id)
            items.append(
                ExperimentSummaryOut(
                    id=exp.id,
                    number=exp.number,
                    title=exp.title,
                    aim=exp.aim,
                    description=exp.description,
                    algorithm=exp.algorithm,
                    experiment_date=exp.experiment_date,
                    created_at=exp.created_at,
                    my_status=sub.status if sub else "not_started",
                    my_faculty_comment=sub.faculty_comment if sub else "",
                    my_submitted_at=sub.submitted_at if sub else None,
                )
            )
    else:
        for exp in experiments:
            count = (
                db.query(Submission)
                .filter(Submission.experiment_id == exp.id)
                .count()
            )
            items.append(
                ExperimentSummaryOut(
                    id=exp.id,
                    number=exp.number,
                    title=exp.title,
                    aim=exp.aim,
                    description=exp.description,
                    algorithm=exp.algorithm,
                    experiment_date=exp.experiment_date,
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
    """Return experiment details (and for students, only their own submission)."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
        )

    my_submission = None
    if current_user.role == "student":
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

    return ExperimentDetailOut(
        id=exp.id,
        number=exp.number,
        title=exp.title,
        aim=exp.aim,
        description=exp.description,
        algorithm=exp.algorithm,
        experiment_date=exp.experiment_date,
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
    """Create a new lab experiment (faculty only)."""
    existing = (
        db.query(Experiment)
        .filter(Experiment.number == payload.number)
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Experiment number {payload.number} already exists",
        )

    exp = Experiment(
        number=payload.number,
        title=payload.title.strip(),
        aim=payload.aim.strip(),
        description=payload.description.strip(),
        algorithm=payload.algorithm.strip(),
        experiment_date=payload.experiment_date,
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
    """Set or edit an experiment's date (faculty only)."""
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first()
    if exp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Experiment not found",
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
        created_at=exp.created_at,
        my_submission=None,
    )


# --- Submissions ---


@app.post("/experiments/{experiment_id}/submit", response_model=SubmissionOut)
def submit_experiment(
    experiment_id: int,
    payload: SubmissionCreate,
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

    # Backend executes the code itself in Docker; abort with 503 if unavailable
    try:
        run_result = run_python_code(payload.code)
    except SandboxUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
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
    """List student submissions for faculty review."""
    query = (
        db.query(Submission, Experiment, User)
        .join(Experiment, Submission.experiment_id == Experiment.id)
        .join(User, Submission.student_id == User.id)
    )
    if experiment_id is not None:
        query = query.filter(Submission.experiment_id == experiment_id)

    rows = query.order_by(Submission.submitted_at.desc()).all()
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
            submitted_at=sub.submitted_at,
            reviewed_at=sub.reviewed_at,
            experiment_number=exp.number,
            experiment_title=exp.title,
            student_name=stu.name,
            student_reg_no=stu.reg_no,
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
    """Approve a submission or request changes with a comment (faculty only)."""
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found",
        )

    now = utc_now()
    comment = payload.comment.strip()
    sub.status = payload.status
    sub.faculty_comment = comment
    sub.reviewed_by = faculty.id
    sub.reviewed_at = now

    # Save the review status and comment against the latest version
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
            submitted_at=sub.submitted_at,
            reviewed_by=faculty.id,
            reviewed_at=now,
        )
        db.add(latest_version)
    else:
        latest_version.status = payload.status
        latest_version.faculty_comment = comment
        latest_version.reviewed_by = faculty.id
        latest_version.reviewed_at = now

    db.commit()
    db.refresh(sub)
    return _to_submission_out(sub)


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
        query = query.filter(SubmissionVersion.student_id == current_user.id)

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
    """List all saved versions of one submission (students: own only; faculty: all)."""
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found",
        )
    if current_user.role == "student" and sub.student_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only view versions of your own submissions",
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


@app.get("/record/pdf")
def download_record_pdf(
    student: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Generate and return the student's A4 lab record PDF (front pages + approved experiments)."""
    rows = (
        db.query(Submission, Experiment)
        .join(Experiment, Submission.experiment_id == Experiment.id)
        .filter(
            Submission.student_id == student.id,
            Submission.status == "approved",
        )
        .order_by(Experiment.number.asc())
        .all()
    )

    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one approved experiment is required to download your record.",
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
    pdf_bytes = build_record_pdf(
        student_name=student.name,
        reg_no=student.reg_no,
        approved_items=approved_items,
    )
    safe_reg = re.sub(r"[^A-Za-z0-9_-]+", "_", student.reg_no).strip("_") or "student"
    filename = f"lab_record_{safe_reg}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
