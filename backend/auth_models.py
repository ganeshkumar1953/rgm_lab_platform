"""SQLAlchemy models for upgraded authentication, 2FA, lockouts, and security events."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)

from database import Base
from models import utc_now


class AuthCode(Base):
    """Single-use expiring activation or password-reset code (stored bcrypt-hashed)."""

    __tablename__ = "auth_codes"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('activation', 'password_reset')",
            name="ck_auth_codes_purpose",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    purpose = Column(String, nullable=False, index=True)
    code_hash = Column(String, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    issued_by = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class RecoveryCode(Base):
    """Single-use bcrypt-hashed 2FA recovery code for faculty and admin users."""

    __tablename__ = "recovery_codes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    code_hash = Column(String, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class RevokedToken(Base):
    """Revoked JWT IDs (jti) created on explicit logout."""

    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String, unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    revoked_at = Column(DateTime, nullable=False, default=utc_now)


class LoginLockout(Base):
    """Persistent failed-login counter and lockout deadline per normalized identifier."""

    __tablename__ = "login_lockouts"

    id = Column(Integer, primary_key=True, index=True)
    identifier_key = Column(String, unique=True, index=True, nullable=False)
    failed_count = Column(Integer, nullable=False, default=0)
    locked_until = Column(Float, nullable=False, default=0.0)
    updated_at = Column(DateTime, nullable=False, default=utc_now)


class SecurityEvent(Base):
    """Audit log of authentication and security events (never stores secrets)."""

    __tablename__ = "security_events"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    identifier = Column(String, nullable=True)
    ip_address = Column(String, nullable=True)
    success = Column(Boolean, nullable=False, default=True)
    detail = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utc_now, index=True)
