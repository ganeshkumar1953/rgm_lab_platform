"""Pydantic schemas for upgraded authentication, activation, 2FA, and security events."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ActivateAccountRequest(BaseModel):
    """Payload for POST /auth/activate."""

    identifier: str = Field(..., min_length=1, max_length=120)
    code: str = Field(..., min_length=4, max_length=64)
    new_password: str = Field(..., min_length=1, max_length=128)


class OtcRequest(BaseModel):
    """Payload for POST /auth/otc (student email OTC generation)."""

    identifier: str = Field(..., min_length=1, max_length=120)
    purpose: Literal["activation", "password_reset"] = "activation"


class PasswordResetRequest(BaseModel):
    """Payload for POST /auth/password-reset."""

    identifier: str = Field(..., min_length=1, max_length=120)
    code: str = Field(..., min_length=4, max_length=64)
    new_password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    """Payload for POST /auth/change-password."""

    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=1, max_length=128)


class MessageResponse(BaseModel):
    """Simple confirmation message response."""

    detail: str


class TotpSetupResponse(BaseModel):
    """Response for POST /auth/2fa/setup."""

    secret: str
    otpauth_uri: str


class TotpConfirmRequest(BaseModel):
    """Payload for POST /auth/2fa/confirm."""

    totp_code: str = Field(..., min_length=6, max_length=12)


class TotpConfirmResponse(BaseModel):
    """Response for POST /auth/2fa/confirm (returns one-time recovery codes once)."""

    detail: str
    recovery_codes: list[str]


class TotpDisableRequest(BaseModel):
    """Payload for POST /auth/2fa/disable."""

    current_password: str = Field(..., min_length=1, max_length=128)
    totp_code: Optional[str] = Field(default=None, max_length=12)
    recovery_code: Optional[str] = Field(default=None, max_length=32)


class AdminIssueAuthCodeRequest(BaseModel):
    """Payload for POST /admin/auth/codes (admin only)."""

    reg_no: str = Field(..., min_length=1, max_length=50)
    purpose: Literal["activation", "password_reset"]
    ttl_minutes: Optional[int] = Field(default=None, ge=1, le=10080)


class AdminIssueAuthCodeResponse(BaseModel):
    """One-time code response from POST /admin/auth/codes."""

    user_id: int
    reg_no: str
    purpose: Literal["activation", "password_reset"]
    code: str
    expires_at: datetime


class AdminUserContactUpdate(BaseModel):
    """Payload for PATCH /admin/users/{user_id}/contact (admin only)."""

    email: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)


class SecurityEventOut(BaseModel):
    """Serialized security audit event (never includes secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    user_id: Optional[int] = None
    identifier: Optional[str] = None
    ip_address: Optional[str] = None
    success: bool
    detail: str
    created_at: datetime
