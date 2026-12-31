"""Pydantic request and response schemas."""

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


# Request size limits to protect server memory and database storage
MAX_CODE_CHARS = 100_000
MAX_RESULT_CHARS = 20_000
MAX_TEXT_FIELD_CHARS = 20_000
MAX_AIM_CHARS = 5_000
MAX_COMMENT_CHARS = 5_000


class LoginRequest(BaseModel):
    """Payload for POST /login (supports legacy `reg_no` or `identifier`, plus optional 2FA)."""

    identifier: Optional[str] = Field(default=None, max_length=120)
    reg_no: Optional[str] = Field(default=None, max_length=120)
    password: str = Field(..., max_length=128)
    totp_code: Optional[str] = Field(default=None, max_length=12)
    recovery_code: Optional[str] = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def require_identifier_or_reg_no(self):
        ident = (self.identifier or self.reg_no or "").strip()
        if not ident:
            raise ValueError("Provide either 'identifier' or 'reg_no'.")
        self.identifier = ident
        return self


class TokenResponse(BaseModel):
    """Response returned by POST /login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = 900
    requires_2fa_setup: bool = False
    requires_password_change: bool = False


class UserOut(BaseModel):
    """Public user information (never includes password_hash or TOTP secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    reg_no: str
    role: Literal["admin", "student", "faculty"]
    email: Optional[str] = None
    phone: Optional[str] = None
    is_activated: bool = False
    must_change_password: bool = False
    totp_enabled: bool = False


class RunCodeRequest(BaseModel):
    """Payload for POST /run (Python only)."""

    language: Literal["python"]
    code: str = Field(..., max_length=MAX_CODE_CHARS)
    dataset_ids: list[int] = Field(default_factory=list, max_length=20)
    experiment_id: Optional[int] = Field(default=None, ge=1)


class RunCodeResponse(BaseModel):
    """Execution result returned by POST /run."""

    stdout: str
    stderr: str
    exit_code: int


class JobStatusOut(BaseModel):
    """Execution job state and optional result/error."""

    job_id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    queue_position: Optional[int] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error: Optional[str] = None
    result: Optional[RunCodeResponse] = None


class QueueStatusOut(BaseModel):
    """Current execution queue capacity and utilization."""

    running_count: int
    queued_count: int
    max_concurrent: int
    max_queue_size: int
    max_active_per_user: int


class NotificationOut(BaseModel):
    """In-app notification representation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    recipient_id: int
    type: str
    title: str
    message: str
    related_entity_type: Optional[str] = None
    related_entity_id: Optional[int] = None
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime


class NotificationListOut(BaseModel):
    """Paginated notification list with total and unread counts."""

    items: list[NotificationOut]
    total: int
    unread_count: int
    limit: int
    offset: int


class UnreadCountOut(BaseModel):
    """Unread notification count."""

    unread_count: int


class MarkAllReadOut(BaseModel):
    """Result of marking all notifications as read."""

    marked_count: int


class ExperimentCreate(BaseModel):
    """Payload for POST /experiments (faculty only)."""

    number: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=200)
    aim: str = Field(..., min_length=1, max_length=MAX_AIM_CHARS)
    description: str = Field(..., min_length=1, max_length=MAX_TEXT_FIELD_CHARS)
    algorithm: str = Field(..., min_length=1, max_length=MAX_TEXT_FIELD_CHARS)
    experiment_date: date
    lab_id: Optional[int] = Field(default=None, ge=1)
    batch_id: Optional[int] = Field(default=None, ge=1)


class ExperimentDateUpdate(BaseModel):
    """Payload for PATCH /experiments/{experiment_id} (faculty only)."""

    experiment_date: date


class ExperimentScopeUpdate(BaseModel):
    """Payload for PATCH /admin/experiments/{experiment_id}/scope (admin only)."""

    lab_id: int = Field(..., ge=1)
    batch_id: Optional[int] = Field(default=None, ge=1)


class SubmissionOut(BaseModel):
    """Submission data returned to student or faculty."""

    id: int
    experiment_id: int
    student_id: int
    code: str
    output: str
    stderr: str
    exit_code: int
    result: str
    status: Literal["submitted", "approved", "changes_requested"]
    faculty_comment: str
    marks: Optional[int] = None
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None


class SimilarCodeMatchOut(BaseModel):
    """Indicates another student's submission has high code similarity."""

    student_reg_no: str
    student_name: str
    similarity_percent: int


class FacultySubmissionOut(SubmissionOut):
    """Submission row enriched with experiment, student, and similarity details for faculty view."""

    experiment_number: int
    experiment_title: str
    student_name: str
    student_reg_no: str
    similar_matches: list[SimilarCodeMatchOut] = Field(default_factory=list)


class SubmissionVersionOut(BaseModel):
    """One saved version of a student submission and its review state."""

    id: int
    submission_id: int
    experiment_id: int
    experiment_number: int
    experiment_title: str
    student_id: int
    student_name: str
    student_reg_no: str
    version_number: int
    code: str
    output: str
    stderr: str
    exit_code: int
    result: str
    status: Literal["submitted", "approved", "changes_requested"]
    faculty_comment: str
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None


class ExperimentSummaryOut(BaseModel):
    """Experiment summary for list view."""

    id: int
    number: int
    title: str
    aim: str
    description: str
    algorithm: str
    experiment_date: Optional[date] = None
    lab_id: Optional[int] = None
    lab_code: Optional[str] = None
    lab_name: Optional[str] = None
    batch_id: Optional[int] = None
    created_at: datetime
    # Student-specific fields (None for faculty)
    my_status: Optional[Literal["not_started", "submitted", "approved", "changes_requested"]] = None
    my_faculty_comment: Optional[str] = None
    my_submitted_at: Optional[datetime] = None
    # Faculty-specific fields (None/empty for students)
    submission_count: Optional[int] = None
    unlock_states: dict[int, bool] = Field(default_factory=dict)


class ExperimentDetailOut(BaseModel):
    """Full experiment detail with the logged-in student's own submission (if any)."""

    id: int
    number: int
    title: str
    aim: str
    description: str
    algorithm: str
    experiment_date: Optional[date] = None
    lab_id: Optional[int] = None
    lab_code: Optional[str] = None
    lab_name: Optional[str] = None
    batch_id: Optional[int] = None
    created_at: datetime
    my_submission: Optional[SubmissionOut] = None


class SubmissionCreate(BaseModel):
    """Payload for POST /experiments/{experiment_id}/submit (student only)."""

    code: str = Field(..., min_length=1, max_length=MAX_CODE_CHARS)
    result: str = Field(..., min_length=1, max_length=MAX_RESULT_CHARS)
    dataset_ids: list[int] = Field(default_factory=list, max_length=20)


class SubmissionReviewRequest(BaseModel):
    """Payload for PATCH /submissions/{submission_id}/review (faculty only)."""

    status: Literal["approved", "changes_requested"]
    comment: str = Field("", max_length=MAX_COMMENT_CHARS)
    marks: Optional[int] = Field(default=None, ge=0, le=100)


class SubmissionReopenRequest(BaseModel):
    """Payload for POST /submissions/{submission_id}/reopen (faculty only)."""

    comment: str = Field("", max_length=MAX_COMMENT_CHARS)


class DraftUpsertRequest(BaseModel):
    """Autosave-friendly payload for PUT /experiments/{experiment_id}/draft."""

    code: str = Field("", max_length=MAX_CODE_CHARS)
    result: str = Field("", max_length=MAX_RESULT_CHARS)


class DraftOut(BaseModel):
    """Private student code draft representation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    experiment_id: int
    student_id: int
    code: str
    result: str
    created_at: datetime
    updated_at: datetime


class DatasetOut(BaseModel):
    """Dataset metadata returned by upload and list endpoints."""

    id: int
    owner_id: int
    owner_name: str
    owner_reg_no: str
    experiment_id: Optional[int] = None
    scope: Literal["personal", "experiment"]
    original_filename: str
    file_ext: str
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


class DatasetPreviewOut(BaseModel):
    """Preview payload returned by GET /datasets/{dataset_id}/preview."""

    dataset_id: int
    original_filename: str
    file_ext: str
    size_bytes: int
    preview: dict


# --- Admin & Classroom Management Schemas ---


class LabCreate(BaseModel):
    """Payload for POST /admin/labs (admin only)."""

    code: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=150)
    branch: str = Field(..., min_length=1, max_length=50)
    year: str = Field(..., min_length=1, max_length=20)
    semester: str = Field(..., min_length=1, max_length=20)
    academic_year: str = Field(..., min_length=1, max_length=20)


class LabUpdate(BaseModel):
    """Payload for PATCH /admin/labs/{lab_id} (admin only)."""

    code: Optional[str] = Field(None, min_length=1, max_length=32)
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    branch: Optional[str] = Field(None, min_length=1, max_length=50)
    year: Optional[str] = Field(None, min_length=1, max_length=20)
    semester: Optional[str] = Field(None, min_length=1, max_length=20)
    academic_year: Optional[str] = Field(None, min_length=1, max_length=20)
    is_active: Optional[bool] = None


class LabOut(BaseModel):
    """Lab representation returned by admin endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    branch: str
    year: str
    semester: str
    academic_year: str
    is_active: bool
    created_at: datetime


class BatchCreate(BaseModel):
    """Payload for POST /admin/batches (admin only)."""

    name: str = Field(..., min_length=1, max_length=50)
    branch: str = Field(..., min_length=1, max_length=50)
    year: str = Field(..., min_length=1, max_length=20)
    semester: str = Field(..., min_length=1, max_length=20)
    academic_year: str = Field(..., min_length=1, max_length=20)


class BatchUpdate(BaseModel):
    """Payload for PATCH /admin/batches/{batch_id} (admin only)."""

    name: Optional[str] = Field(None, min_length=1, max_length=50)
    branch: Optional[str] = Field(None, min_length=1, max_length=50)
    year: Optional[str] = Field(None, min_length=1, max_length=20)
    semester: Optional[str] = Field(None, min_length=1, max_length=20)
    academic_year: Optional[str] = Field(None, min_length=1, max_length=20)
    is_active: Optional[bool] = None


class BatchOut(BaseModel):
    """Batch/Section representation returned by admin endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    branch: str
    year: str
    semester: str
    academic_year: str
    is_active: bool
    created_at: datetime


class FacultyAssignmentCreate(BaseModel):
    """Payload for POST /admin/assignments (admin only)."""

    faculty_id: int = Field(..., ge=1)
    lab_id: int = Field(..., ge=1)
    batch_id: int = Field(..., ge=1)


class FacultyAssignmentUpdate(BaseModel):
    """Payload for PATCH /admin/assignments/{assignment_id} (admin only)."""

    faculty_id: Optional[int] = Field(None, ge=1)
    lab_id: Optional[int] = Field(None, ge=1)
    batch_id: Optional[int] = Field(None, ge=1)
    is_active: Optional[bool] = None


class FacultyAssignmentOut(BaseModel):
    """Enriched faculty assignment representation."""

    id: int
    faculty_id: int
    faculty_name: str
    faculty_reg_no: str
    lab_id: int
    lab_code: str
    lab_name: str
    batch_id: int
    batch_name: str
    academic_year: str
    is_active: bool
    assigned_at: datetime


class StudentEnrollmentCreate(BaseModel):
    """Payload for POST /admin/enrollments (admin only)."""

    student_id: int = Field(..., ge=1)
    batch_id: int = Field(..., ge=1)


class StudentEnrollmentUpdate(BaseModel):
    """Payload for PATCH /admin/enrollments/{enrollment_id} (admin only)."""

    batch_id: Optional[int] = Field(None, ge=1)
    is_active: Optional[bool] = None


class StudentEnrollmentOut(BaseModel):
    """Enriched student enrollment representation."""

    id: int
    student_id: int
    student_name: str
    student_reg_no: str
    batch_id: int
    batch_name: str
    academic_year: str
    is_active: bool
    enrolled_at: datetime


class RosterImportRecordOut(BaseModel):
    """Validation/import outcome for a single CSV or XLSX row."""

    row_number: int
    reg_no: str
    name: str
    batch_id: Optional[int] = None
    batch_name: Optional[str] = None
    status: Literal["successful", "skipped", "failed"]
    action: Literal["create_student", "create_and_enroll", "enroll_existing", "none"]
    reason: str


class RosterImportResponse(BaseModel):
    """Summary returned by POST /admin/roster/preview and POST /admin/roster/import."""

    filename: str
    mode: Literal["preview", "import"]
    total_rows: int
    successful_count: int
    skipped_count: int
    failed_count: int
    created_users_count: int
    enrolled_count: int
    records: list[RosterImportRecordOut]


class AllocationPdfRecordOut(BaseModel):
    """Single extracted student-to-faculty mapping from an allocation PDF."""

    row_number: int
    page_number: int
    raw_line: str
    student_reg_no: str
    student_id: Optional[int] = None
    student_name: Optional[str] = None
    faculty_ref: str
    faculty_id: Optional[int] = None
    faculty_reg_no: Optional[str] = None
    faculty_name: Optional[str] = None
    status: Literal["valid", "unmatched", "duplicate", "ambiguous"]
    reason: str


class AllocationPdfPreviewResponse(BaseModel):
    """Dry-run preview response for POST /admin/allocations/pdf/preview."""

    filename: str
    lab_id: int
    lab_code: str
    batch_id: int
    batch_name: str
    pages_scanned: int
    extracted_text_length: int
    total_records: int
    valid_count: int
    unmatched_count: int
    duplicate_count: int
    ambiguous_count: int
    warnings: list[str]
    records: list[AllocationPdfRecordOut]


class AllocationMappingItem(BaseModel):
    """Confirmed (student_id, faculty_id) mapping item for apply."""

    student_id: int = Field(..., ge=1)
    faculty_id: int = Field(..., ge=1)


class AllocationPdfApplyRequest(BaseModel):
    """Explicit admin confirmation payload for POST /admin/allocations/pdf/apply."""

    lab_id: int = Field(..., ge=1)
    batch_id: int = Field(..., ge=1)
    confirm: bool
    mappings: list[AllocationMappingItem] = Field(..., max_length=5_000)


class AllocationPdfApplyRecordOut(BaseModel):
    """Outcome for one confirmed mapping item."""

    student_id: int
    faculty_id: int
    status: Literal["applied", "skipped", "failed"]
    reason: str


class AllocationPdfApplyResponse(BaseModel):
    """Summary returned by POST /admin/allocations/pdf/apply."""

    lab_id: int
    batch_id: int
    assignments_created: int
    assignments_skipped: int
    enrollments_created: int
    enrollments_skipped: int
    failed_count: int
    records: list[AllocationPdfApplyRecordOut]


class OpenLabSlotOut(BaseModel):
    """Currently open timetabled lab session for a student."""

    lab_id: int
    lab_code: str
    lab_name: str
    batch_id: int
    batch_name: str
    start_time: str
    end_time: str
    period_end_at: str


class StudentSessionStatusOut(BaseModel):
    """Active lab session status and period-end timestamp for student auto-logout."""

    timetable_configured: bool
    is_holiday: bool
    holiday_name: Optional[str] = None
    open_labs: list[OpenLabSlotOut]
    period_end_at: Optional[str] = None
    server_time: str


class TimetableSlotCreate(BaseModel):
    """Admin payload to create a weekly timetable slot."""

    lab_id: int = Field(..., ge=1)
    batch_id: int = Field(..., ge=1)
    day_of_week: int = Field(..., ge=0, le=6)
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")


class TimetableSlotOut(BaseModel):
    """Timetable slot response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    lab_id: int
    batch_id: int
    day_of_week: int
    start_time: str
    end_time: str
    is_active: bool


class HolidayCreate(BaseModel):
    """Admin payload to create a holiday date."""

    holiday_date: date
    name: str = Field(..., min_length=1, max_length=120)


class HolidayOut(BaseModel):
    """Holiday response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    holiday_date: date
    name: str


class ExperimentUnlockUpdate(BaseModel):
    """Payload to lock or unlock an experiment for a batch."""

    batch_id: int = Field(..., ge=1)
    is_unlocked: bool


class MarkAuditLogOut(BaseModel):
    """Audit log entry for a submission mark change."""

    id: int
    submission_id: int
    experiment_id: int
    student_id: int
    changed_by: int
    changed_by_name: str
    old_marks: Optional[int] = None
    new_marks: Optional[int] = None
    reason: str
    created_at: datetime


class FacultySectionOut(BaseModel):
    """Assigned or substitute lab+batch section for a faculty member."""

    lab_id: int
    lab_code: str
    lab_name: str
    batch_id: int
    batch_name: str
    is_substitute: bool = False


class FacultyStudentOut(BaseModel):
    """Student progress summary for faculty Students view."""

    id: int
    name: str
    reg_no: str
    email: Optional[str] = None
    batch_names: list[str]
    submitted_count: int
    approved_count: int
    total_experiments: int


class FacultyRescheduleCreate(BaseModel):
    """Faculty payload to reschedule or add a makeup/holiday override session."""

    lab_id: int = Field(..., ge=1)
    batch_id: int = Field(..., ge=1)
    override_date: date
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    override_type: Literal["makeup", "rescheduled", "cancelled"] = "makeup"
    note: str = Field("", max_length=200)


class SessionOverrideOut(BaseModel):
    """Session override / reschedule response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    lab_id: int
    batch_id: int
    override_date: date
    start_time: str
    end_time: str
    override_type: str
    substitute_faculty_id: Optional[int] = None
    note: str
    created_at: datetime


class AdminUserCreate(BaseModel):
    """Admin payload to create an individual student or faculty account."""

    reg_no: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    role: Literal["student", "faculty"]
    email: Optional[str] = Field(default=None, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=32)
    initial_password: Optional[str] = Field(default=None, min_length=10, max_length=128)


class AdminSubstituteCreate(BaseModel):
    """Admin payload to assign a substitute faculty to a session."""

    lab_id: int = Field(..., ge=1)
    batch_id: int = Field(..., ge=1)
    substitute_faculty_id: int = Field(..., ge=1)
    override_date: date
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    note: str = Field("", max_length=200)


class AdminAssignmentImportOut(BaseModel):
    """Summary returned by POST /admin/assignments/import."""

    created: int
    skipped: int
    failed: int
    errors: list[str]


class AdminProgressRowOut(BaseModel):
    """Section/lab progress summary for admin dashboard."""

    lab_id: int
    lab_code: str
    lab_name: str
    batch_id: int
    batch_name: str
    student_count: int
    experiment_count: int
    submitted_count: int
    approved_count: int
    changes_requested_count: int


class AdminActivityItemOut(BaseModel):
    """Unified activity log entry combining security, mark audit, and submission events."""

    source: Literal["security", "marks", "submission"]
    title: str
    actor: str
    detail: str
    created_at: datetime
