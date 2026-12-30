"""Security helpers: password policy, multi-identifier login, codes, TOTP 2FA, lockouts, rate limits, and audit logs."""

import base64
from collections import deque
from datetime import datetime, timedelta
from email.message import EmailMessage
import hashlib
import hmac
import logging
import os
from pathlib import Path
import re
import secrets
import smtplib
import struct
import threading
import time
from typing import Callable, Optional
from urllib.parse import quote

from dotenv import load_dotenv
from sqlalchemy import func
from sqlalchemy.orm import Session

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

from auth import hash_password, verify_password
from auth_models import AuthCode, LoginLockout, RecoveryCode, SecurityEvent
from models import User, utc_now

logger = logging.getLogger("security")

COLLEGE_EMAIL_DOMAIN = "@rgmcet.edu.in"
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128

MAX_FAILED_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 5 * 60

DEFAULT_ACTIVATION_TTL_MINUTES = 24 * 60  # 24 hours
DEFAULT_RESET_TTL_MINUTES = 30  # 30 minutes
OTC_TTL_MINUTES = 10
OTC_MAX_ATTEMPTS = 5
OTC_RESEND_COOLDOWN_SECONDS = 60
RECOVERY_CODE_COUNT = 8
TOTP_STEP_SECONDS = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1  # accept current step +/- 1 for clock skew
TOTP_ISSUER = "RGM Lab Platform"

# Curated lowercase set of common/weak passwords to reject
COMMON_PASSWORDS = {
    "password",
    "password123",
    "password1234",
    "1234567890",
    "12345678901",
    "123456789012",
    "qwerty1234",
    "qwertyuiop",
    "admin12345",
    "admin123456",
    "student123",
    "student1234",
    "faculty123",
    "faculty1234",
    "rgmcet1234",
    "rgmcet2026",
    "welcome123",
    "welcome1234",
    "letmein123",
    "iloveyou12",
    "changeme12",
    "changeme123",
    "abcdef1234",
    "abcdefghij",
    "0000000000",
    "1111111111",
    "aaaaaaaaaa",
}

# Unambiguous uppercase alphanumeric alphabet for human-typeable codes
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def is_auth_strict() -> bool:
    """Return True when AUTH_STRICT env var enables mandatory activation and faculty/admin 2FA."""
    raw = os.getenv("AUTH_STRICT", "false").strip().lower()
    return raw in ("1", "true", "yes", "on")


def normalize_phone(raw: str) -> str:
    """Normalize a phone string to digits only (stripping spaces, dashes, parens, leading +)."""
    digits = re.sub(r"\D+", "", raw or "")
    # Strip leading 91 country code when 12 digits (Indian mobile format)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits


def normalize_code(raw: str) -> str:
    """Normalize user-entered activation, reset, or recovery codes (strip dashes/spaces, uppercase)."""
    return re.sub(r"[\s\-]+", "", (raw or "").strip()).upper()


def validate_password_strength(
    password: str,
    reg_no: str,
    email: Optional[str] = None,
) -> None:
    """Enforce password policy: >=10 chars, not containing reg_no, not in common list.

    Raises ValueError with a user-friendly message on violation.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must not exceed {MAX_PASSWORD_LENGTH} characters."
        )
    lowered = password.lower()
    if reg_no and reg_no.strip().lower() in lowered:
        raise ValueError("Password must not contain your registration number or faculty ID.")
    if email:
        local_part = email.split("@", 1)[0].strip().lower()
        if len(local_part) >= 4 and local_part in lowered:
            raise ValueError("Password must not contain your email username.")
    if lowered in COMMON_PASSWORDS or len(set(lowered)) < 4:
        raise ValueError("Password is too common or predictable. Choose a stronger password.")


def resolve_user_by_identifier(db: Session, raw_identifier: str) -> Optional[User]:
    """Resolve a user by reg_no, reg_no@rgmcet.edu.in, or (for faculty/admin) email/phone."""
    ident = (raw_identifier or "").strip()
    if not ident:
        return None
    ident_lower = ident.lower()

    # 1. College email form: <reg_no>@rgmcet.edu.in -> match reg_no for any role
    if ident_lower.endswith(COLLEGE_EMAIL_DOMAIN):
        candidate_reg = ident[: -len(COLLEGE_EMAIL_DOMAIN)].strip()
        if candidate_reg:
            user = (
                db.query(User)
                .filter(func.lower(User.reg_no) == candidate_reg.lower())
                .first()
            )
            if user is not None:
                return user

    # 2. Direct reg_no / faculty ID match (case-insensitive)
    user = db.query(User).filter(func.lower(User.reg_no) == ident_lower).first()
    if user is not None:
        return user

    # 3. Faculty/Admin email login
    if "@" in ident:
        user = (
            db.query(User)
            .filter(
                User.role.in_(("faculty", "admin")),
                User.email.isnot(None),
                func.lower(User.email) == ident_lower,
            )
            .first()
        )
        if user is not None:
            return user

    # 4. Faculty/Admin phone login
    digits = normalize_phone(ident)
    if len(digits) >= 7:
        candidates = (
            db.query(User)
            .filter(User.role.in_(("faculty", "admin")), User.phone.isnot(None))
            .all()
        )
        for cand in candidates:
            if normalize_phone(cand.phone or "") == digits:
                return cand

    return None


def _generate_formatted_code(groups: int = 3, group_len: int = 4) -> str:
    return "-".join(
        "".join(secrets.choice(_CODE_ALPHABET) for _ in range(group_len))
        for _ in range(groups)
    )


def issue_auth_code(
    db: Session,
    user: User,
    purpose: str,
    ttl_minutes: Optional[int] = None,
    issued_by: str = "admin",
) -> tuple[str, AuthCode]:
    """Issue a single-use expiring activation or password-reset code (stored bcrypt-hashed)."""
    if purpose not in ("activation", "password_reset"):
        raise ValueError("Invalid code purpose.")
    if ttl_minutes is None:
        ttl_minutes = (
            DEFAULT_ACTIVATION_TTL_MINUTES
            if purpose == "activation"
            else DEFAULT_RESET_TTL_MINUTES
        )

    now = utc_now()
    # Revoke any previously issued unused codes for the same (user, purpose)
    prior_codes = (
        db.query(AuthCode)
        .filter(
            AuthCode.user_id == user.id,
            AuthCode.purpose == purpose,
            AuthCode.used_at.is_(None),
            AuthCode.revoked_at.is_(None),
        )
        .all()
    )
    for prior in prior_codes:
        prior.revoked_at = now

    plain_code = _generate_formatted_code(groups=3, group_len=4)
    normalized = normalize_code(plain_code)
    row = AuthCode(
        user_id=user.id,
        purpose=purpose,
        code_hash=hash_password(normalized),
        expires_at=now + timedelta(minutes=ttl_minutes),
        issued_by=issued_by,
        created_at=now,
    )
    db.add(row)
    return plain_code, row


def verify_and_consume_auth_code(
    db: Session,
    user_id: int,
    purpose: str,
    raw_code: str,
) -> Optional[AuthCode]:
    """Verify an unexpired, unused, unrevoked code (<5 tries) and mark it used."""
    normalized = normalize_code(raw_code)
    if not normalized:
        return None
    now = utc_now()
    candidates = (
        db.query(AuthCode)
        .filter(
            AuthCode.user_id == user_id,
            AuthCode.purpose == purpose,
            AuthCode.used_at.is_(None),
            AuthCode.revoked_at.is_(None),
            AuthCode.expires_at > now,
            AuthCode.attempts < OTC_MAX_ATTEMPTS,
        )
        .order_by(AuthCode.created_at.desc())
        .all()
    )
    for row in candidates:
        if verify_password(normalized, row.code_hash):
            row.used_at = now
            return row

    if candidates:
        latest = candidates[0]
        latest.attempts = (latest.attempts or 0) + 1
        if latest.attempts >= OTC_MAX_ATTEMPTS:
            latest.revoked_at = now
        db.commit()
    return None


def check_otc_resend_cooldown(
    db: Session,
    user_id: int,
    purpose: str,
) -> Optional[int]:
    """Return seconds remaining in 60s resend cooldown, or None if allowed."""
    latest = (
        db.query(AuthCode)
        .filter(
            AuthCode.user_id == user_id,
            AuthCode.purpose == purpose,
        )
        .order_by(AuthCode.created_at.desc())
        .first()
    )
    if latest is None or latest.created_at is None:
        return None
    elapsed = (utc_now() - latest.created_at).total_seconds()
    if elapsed < OTC_RESEND_COOLDOWN_SECONDS:
        return max(1, int(OTC_RESEND_COOLDOWN_SECONDS - elapsed + 0.999))
    return None


def send_otc_email(
    to_email: str,
    reg_no: str,
    purpose: str,
    plain_code: str,
) -> None:
    """Send a one-time code to the student's @rgmcet.edu.in address via Gmail SMTP."""
    # Reload .env if present (no-op if env vars are already set)
    load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    if not smtp_user or not smtp_password:
        raise RuntimeError("SMTP_USER and SMTP_PASSWORD must be configured in backend/.env.")

    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    smtp_port = int(os.getenv("SMTP_PORT", "465").strip() or "465")

    action_label = "Account Activation" if purpose == "activation" else "Password Reset"
    msg = EmailMessage()
    msg["Subject"] = f"RGM Lab Platform - {action_label} Code"
    msg["From"] = smtp_user
    msg["To"] = to_email
    msg.set_content(
        f"Hello {reg_no},\n\n"
        f"Your one-time {action_label.lower()} code is: {plain_code}\n\n"
        f"This code expires in {OTC_TTL_MINUTES} minutes, can be used once, "
        f"and allows up to {OTC_MAX_ATTEMPTS} attempts.\n"
        f"If you did not request this code, please ignore this email.\n"
    )

    if smtp_port == 587:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as server:
            server.login(smtp_user, smtp_password)
            server.send_message(msg)


# --- TOTP 2FA (RFC 6238, stdlib only) & Recovery Codes ---


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32 TOTP secret (unpadded)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def build_totp_uri(reg_no: str, secret: str) -> str:
    """Build an otpauth:// provisioning URI for authenticator apps."""
    label = quote(f"{TOTP_ISSUER}:{reg_no}")
    issuer = quote(TOTP_ISSUER)
    return f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&digits={TOTP_DIGITS}&period={TOTP_STEP_SECONDS}"


def compute_totp(secret: str, timestamp: Optional[float] = None) -> str:
    """Compute the 6-digit RFC 6238 TOTP code for the given Base32 secret."""
    ts = time.time() if timestamp is None else timestamp
    counter = int(ts // TOTP_STEP_SECONDS)
    padded = secret.upper() + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)


def verify_totp_code(
    secret: Optional[str],
    raw_code: str,
    timestamp: Optional[float] = None,
) -> bool:
    """Verify a 6-digit TOTP code within +/- TOTP_WINDOW time steps."""
    if not secret:
        return False
    code = re.sub(r"\s+", "", raw_code or "")
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return False
    now = time.time() if timestamp is None else timestamp
    for step_offset in range(-TOTP_WINDOW, TOTP_WINDOW + 1):
        expected = compute_totp(secret, now + step_offset * TOTP_STEP_SECONDS)
        if hmac.compare_digest(code, expected):
            return True
    return False


def replace_recovery_codes(db: Session, user_id: int) -> list[str]:
    """Delete old recovery codes for a user, store 8 new bcrypt-hashed codes, return plaintext once."""
    db.query(RecoveryCode).filter(RecoveryCode.user_id == user_id).delete()
    now = utc_now()
    plain_codes: list[str] = []
    for _ in range(RECOVERY_CODE_COUNT):
        code = _generate_formatted_code(groups=2, group_len=4)
        plain_codes.append(code)
        db.add(
            RecoveryCode(
                user_id=user_id,
                code_hash=hash_password(normalize_code(code)),
                created_at=now,
            )
        )
    return plain_codes


def consume_recovery_code(db: Session, user_id: int, raw_code: str) -> bool:
    """Consume a single-use recovery code if valid. Returns True on match."""
    normalized = normalize_code(raw_code)
    if not normalized:
        return False
    rows = (
        db.query(RecoveryCode)
        .filter(
            RecoveryCode.user_id == user_id,
            RecoveryCode.used_at.is_(None),
        )
        .all()
    )
    now = utc_now()
    for row in rows:
        if verify_password(normalized, row.code_hash):
            row.used_at = now
            return True
    return False


# --- Persistent Login Lockouts ---


def _lockout_key(raw_identifier: str) -> str:
    ident = (raw_identifier or "").strip().lower()
    if ident.endswith(COLLEGE_EMAIL_DOMAIN):
        ident = ident[: -len(COLLEGE_EMAIL_DOMAIN)].strip()
    return ident


def check_login_lockout(
    db: Session,
    raw_identifier: str,
    now_fn: Callable[[], float] = time.time,
) -> Optional[int]:
    """Return remaining lock seconds if locked, else None (clearing expired locks)."""
    key = _lockout_key(raw_identifier)
    if not key:
        return None
    row = db.query(LoginLockout).filter(LoginLockout.identifier_key == key).first()
    if row is None:
        return None
    now = now_fn()
    if row.locked_until > now:
        return int(row.locked_until - now + 0.999)
    if row.locked_until:
        db.delete(row)
        db.commit()
    return None


def record_failed_login(
    db: Session,
    raw_identifier: str,
    now_fn: Callable[[], float] = time.time,
) -> bool:
    """Increment failure counter; return True if this attempt triggered a lockout."""
    key = _lockout_key(raw_identifier)
    if not key:
        return False
    now = now_fn()
    row = db.query(LoginLockout).filter(LoginLockout.identifier_key == key).first()
    if row is None:
        row = LoginLockout(
            identifier_key=key,
            failed_count=1,
            locked_until=0.0,
            updated_at=utc_now(),
        )
        db.add(row)
    else:
        row.failed_count += 1
        row.updated_at = utc_now()

    locked_now = False
    if row.failed_count >= MAX_FAILED_LOGIN_ATTEMPTS:
        row.locked_until = now + LOGIN_LOCKOUT_SECONDS
        locked_now = True
    db.commit()
    return locked_now


def clear_login_lockout(db: Session, raw_identifier: str) -> None:
    """Reset lockout state after a successful login or password reset."""
    key = _lockout_key(raw_identifier)
    if not key:
        return
    db.query(LoginLockout).filter(LoginLockout.identifier_key == key).delete()
    db.commit()


# --- Auth Rate Limiter (sliding window per IP + bucket) ---

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = {}


def reset_rate_limits() -> None:
    """Clear in-memory auth rate-limit buckets (used by tests)."""
    with _rate_lock:
        _rate_buckets.clear()


def check_auth_rate_limit(
    bucket_key: str,
    limit: Optional[int] = None,
    window_seconds: int = 60,
    now_fn: Callable[[], float] = time.time,
) -> bool:
    """Return True if within limit, False if rate-limited."""
    max_req = limit
    if max_req is None:
        raw = os.getenv("AUTH_RATE_LIMIT_PER_MIN", "30").strip()
        try:
            max_req = max(1, int(raw))
        except ValueError:
            max_req = 30

    now = now_fn()
    cutoff = now - window_seconds
    with _rate_lock:
        q = _rate_buckets.setdefault(bucket_key, deque())
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= max_req:
            return False
        q.append(now)
        return True


# --- Security Event Logging (never stores secrets) ---


def log_security_event(
    db: Session,
    *,
    event_type: str,
    user_id: Optional[int] = None,
    identifier: Optional[str] = None,
    ip_address: Optional[str] = None,
    success: bool = True,
    detail: str = "",
    commit: bool = True,
) -> SecurityEvent:
    """Record a secret-free security event in DB and Python logger."""
    safe_ident = (identifier or "").strip()[:120] or None
    event = SecurityEvent(
        event_type=event_type,
        user_id=user_id,
        identifier=safe_ident,
        ip_address=(ip_address or "")[:64] or None,
        success=success,
        detail=(detail or "")[:500],
        created_at=utc_now(),
    )
    db.add(event)
    if commit:
        db.commit()
    logger.info(
        "security_event type=%s success=%s user_id=%s identifier=%s ip=%s detail=%s",
        event_type,
        success,
        user_id,
        safe_ident,
        ip_address,
        event.detail,
    )
    return event
