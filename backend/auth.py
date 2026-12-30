"""Password hashing (bcrypt) and short-lived revocable JWT authentication helpers."""

from datetime import datetime, timedelta, timezone
import os
import secrets
from typing import Optional
import uuid

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from auth_models import RevokedToken
from database import get_db
from models import User, utc_now

# Use JWT_SECRET_KEY from the environment, or generate a random key for this process
SECRET_KEY = os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(32)
ALGORITHM = "HS256"
ROLE_ACCESS_TOKEN_EXPIRE_MINUTES: dict[str, int] = {
    "student": 5 * 60,  # 5 hours (300 minutes)
    "faculty": 4 * 60,  # 4 hours (240 minutes)
    "admin": 30,        # 30 minutes
}
DEFAULT_ACCESS_TOKEN_EXPIRE_MINUTES = 30
SETUP_2FA_TOKEN_EXPIRE_MINUTES = 10

# Reads the "Authorization: Bearer <token>" header
bearer_scheme = HTTPBearer()


def get_access_token_expire_minutes(role: str = "admin") -> int:
    """Return configured token lifetime in minutes for the given role."""
    role_env = f"{role.upper()}_TOKEN_EXPIRE_MINUTES"
    raw = os.getenv(role_env, "").strip() or os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "").strip()
    default_minutes = ROLE_ACCESS_TOKEN_EXPIRE_MINUTES.get(
        role, DEFAULT_ACCESS_TOKEN_EXPIRE_MINUTES
    )
    if not raw:
        return default_minutes
    try:
        return max(1, int(raw))
    except ValueError:
        return default_minutes


def hash_password(password: str) -> str:
    """Hash a plain-text password using bcrypt."""
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Check a plain-text password against a stored bcrypt hash."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        password_hash.encode("utf-8"),
    )


def create_access_token(
    user_id: int,
    role: str,
    token_version: int = 1,
    scope: str = "access",
    expires_minutes: Optional[int] = None,
) -> str:
    """Create a short-lived signed JWT containing sub, role, jti, token_version, and scope."""
    ttl = (
        expires_minutes
        if expires_minutes is not None
        else (
            SETUP_2FA_TOKEN_EXPIRE_MINUTES
            if scope == "2fa_setup"
            else get_access_token_expire_minutes(role)
        )
    )
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=ttl)
    payload = {
        "sub": str(user_id),
        "role": role,
        "jti": uuid.uuid4().hex,
        "tv": token_version,
        "scope": scope,
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT signature and expiry."""
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])


def revoke_token_jti(db: Session, payload: dict) -> None:
    """Persist a token's jti in revoked_tokens so it cannot be reused after logout."""
    jti = payload.get("jti")
    if not jti:
        return
    if db.query(RevokedToken.id).filter(RevokedToken.jti == jti).first() is not None:
        return
    exp_ts = payload.get("exp")
    if isinstance(exp_ts, (int, float)):
        expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc).replace(tzinfo=None)
    else:
        expires_at = utc_now() + timedelta(
            minutes=get_access_token_expire_minutes(str(payload.get("role", "admin")))
        )
    db.add(
        RevokedToken(
            jti=str(jti),
            user_id=int(payload["sub"]),
            expires_at=expires_at,
            revoked_at=utc_now(),
        )
    )
    # Opportunistically prune already-expired revocation rows
    db.query(RevokedToken).filter(RevokedToken.expires_at < utc_now()).delete()
    db.commit()


def _resolve_user_from_token(
    credentials: HTTPAuthorizationCredentials,
    db: Session,
    allow_2fa_setup: bool = False,
    allow_password_change: bool = False,
) -> tuple[User, dict]:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload.get("sub", ""))
    except (jwt.PyJWTError, ValueError):
        raise unauthorized

    jti = payload.get("jti")
    if jti:
        revoked = (
            db.query(RevokedToken.id).filter(RevokedToken.jti == str(jti)).first()
        )
        if revoked is not None:
            raise unauthorized

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise unauthorized

    # Check token_version for instant revocation on password change/reset/activation
    token_tv = payload.get("tv")
    if token_tv is not None and int(token_tv) != int(user.token_version or 1):
        raise unauthorized

    scope = payload.get("scope", "access")
    if scope == "2fa_setup":
        if not allow_2fa_setup:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="2FA enrollment required for faculty and admin accounts",
            )
    elif scope == "password_change":
        if not allow_password_change:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Password change required before accessing this resource",
            )
    elif scope != "access":
        raise unauthorized

    return user, payload


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate the Bearer JWT and return the matching User row."""
    user, _ = _resolve_user_from_token(credentials, db, allow_2fa_setup=False)
    return user


def get_current_user_and_token(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> tuple[User, dict]:
    """Return both the authenticated user and decoded JWT payload (used by logout)."""
    return _resolve_user_from_token(
        credentials, db, allow_2fa_setup=True, allow_password_change=True
    )


def get_user_for_password_change(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Allow normal access tokens and restricted password_change tokens for password updates."""
    user, _ = _resolve_user_from_token(
        credentials, db, allow_password_change=True
    )
    return user


def get_user_for_2fa_setup(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Allow both normal access tokens and restricted 2fa_setup tokens for 2FA enrollment."""
    user, _ = _resolve_user_from_token(credentials, db, allow_2fa_setup=True)
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Allow only admin users."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


def require_faculty(current_user: User = Depends(get_current_user)) -> User:
    """Allow only faculty users."""
    if current_user.role != "faculty":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Faculty access required",
        )
    return current_user


def require_student(current_user: User = Depends(get_current_user)) -> User:
    """Allow only student users."""
    if current_user.role != "student":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student access required",
        )
    return current_user
