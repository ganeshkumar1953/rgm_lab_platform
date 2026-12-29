"""Pydantic request and response schemas."""

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# Request size limits to protect server memory and database storage
MAX_CODE_CHARS = 100_000
MAX_RESULT_CHARS = 20_000
MAX_TEXT_FIELD_CHARS = 20_000
MAX_AIM_CHARS = 5_000
MAX_COMMENT_CHARS = 5_000


class LoginRequest(BaseModel):
    """Payload for POST /login."""

    reg_no: str = Field(..., max_length=50)
    password: str = Field(..., max_length=128)


class TokenResponse(BaseModel):
    """Response returned by POST /login."""

    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    """Public user information (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    reg_no: str
    role: Literal["student", "faculty"]


class RunCodeRequest(BaseModel):
    """Payload for POST /run (Python only)."""

    language: Literal["python"]
    code: str = Field(..., max_length=MAX_CODE_CHARS)


class RunCodeResponse(BaseModel):
    """Execution result returned by POST /run."""

    stdout: str
    stderr: str
    exit_code: int


class ExperimentCreate(BaseModel):
    """Payload for POST /experiments (faculty only)."""

    number: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=200)
    aim: str = Field(..., min_length=1, max_length=MAX_AIM_CHARS)
    description: str = Field(..., min_length=1, max_length=MAX_TEXT_FIELD_CHARS)
    algorithm: str = Field(..., min_length=1, max_length=MAX_TEXT_FIELD_CHARS)
    experiment_date: date


class ExperimentDateUpdate(BaseModel):
    """Payload for PATCH /experiments/{experiment_id} (faculty only)."""

    experiment_date: date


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
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None


class FacultySubmissionOut(SubmissionOut):
    """Submission row enriched with experiment and student details for faculty view."""

    experiment_number: int
    experiment_title: str
    student_name: str
    student_reg_no: str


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
    created_at: datetime
    # Student-specific fields (None for faculty)
    my_status: Optional[Literal["not_started", "submitted", "approved", "changes_requested"]] = None
    my_faculty_comment: Optional[str] = None
    my_submitted_at: Optional[datetime] = None
    # Faculty-specific field (None for students)
    submission_count: Optional[int] = None


class ExperimentDetailOut(BaseModel):
    """Full experiment detail with the logged-in student's own submission (if any)."""

    id: int
    number: int
    title: str
    aim: str
    description: str
    algorithm: str
    experiment_date: Optional[date] = None
    created_at: datetime
    my_submission: Optional[SubmissionOut] = None


class SubmissionCreate(BaseModel):
    """Payload for POST /experiments/{experiment_id}/submit (student only)."""

    code: str = Field(..., min_length=1, max_length=MAX_CODE_CHARS)
    result: str = Field(..., min_length=1, max_length=MAX_RESULT_CHARS)


class SubmissionReviewRequest(BaseModel):
    """Payload for PATCH /submissions/{submission_id}/review (faculty only)."""

    status: Literal["approved", "changes_requested"]
    comment: str = Field("", max_length=MAX_COMMENT_CHARS)
