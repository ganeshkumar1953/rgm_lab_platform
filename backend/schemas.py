"""Pydantic request and response schemas."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UserCreate(BaseModel):
    """Payload for POST /register."""

    name: str = Field(..., min_length=1, max_length=100)
    reg_no: str = Field(..., min_length=1, max_length=50)
    password: str = Field(..., min_length=4, max_length=72)
    role: Literal["student", "faculty"]


class LoginRequest(BaseModel):
    """Payload for POST /login."""

    reg_no: str
    password: str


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
    """Payload for POST /run (Python only in Milestone 2)."""

    language: Literal["python"]
    code: str


class RunCodeResponse(BaseModel):
    """Execution result returned by POST /run."""

    stdout: str
    stderr: str
    exit_code: int
