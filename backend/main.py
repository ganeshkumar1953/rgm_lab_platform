"""FastAPI entry point for Milestone 1: authentication and /me."""

import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from auth import create_access_token, get_current_user, hash_password, verify_password
from database import Base, SessionLocal, engine, get_db
from models import User
from schemas import (
    LoginRequest,
    RunCodeRequest,
    RunCodeResponse,
    TokenResponse,
    UserCreate,
    UserOut,
)
from seed import seed_users

# Maximum execution time (in seconds) for submitted Python code
RUN_TIMEOUT_SECONDS = 5


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create database tables and seed default users on startup."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_users(db)
    finally:
        db.close()
    yield


app = FastAPI(title="College Lab Platform API", lifespan=lifespan)

# Allow the local Vite dev server (localhost / 127.0.0.1) to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    """Register a new student or faculty user."""
    reg_no = payload.reg_no.strip()
    existing = db.query(User).filter(User.reg_no == reg_no).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Registration number is already registered",
        )

    user = User(
        name=payload.name.strip(),
        reg_no=reg_no,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate a user by reg_no and password and return a JWT."""
    user = db.query(User).filter(User.reg_no == payload.reg_no.strip()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid registration number or password",
        )

    token = create_access_token(user_id=user.id, role=user.role)
    return TokenResponse(access_token=token)


@app.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user's details."""
    return current_user


def _to_text(value: str | bytes | None) -> str:
    """Safely convert subprocess stdout/stderr (str, bytes, or None) to text."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


@app.post("/run", response_model=RunCodeResponse)
def run_code(
    payload: RunCodeRequest,
    current_user: User = Depends(get_current_user),
):
    """Run Python code inside a temporary folder with a 5-second timeout."""
    # TemporaryDirectory automatically deletes the folder and script when done
    with tempfile.TemporaryDirectory() as temp_dir:
        script_path = Path(temp_dir) / "main.py"
        script_path.write_text(payload.code, encoding="utf-8")

        try:
            result = subprocess.run(
                [sys.executable, "-u", str(script_path)],
                cwd=temp_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=RUN_TIMEOUT_SECONDS,
            )
            return RunCodeResponse(
                stdout=result.stdout,
                stderr=result.stderr,
                exit_code=result.returncode,
            )
        except subprocess.TimeoutExpired as exc:
            # Return any output printed before timeout plus a clear error message
            partial_stdout = _to_text(exc.stdout)
            partial_stderr = _to_text(exc.stderr)
            timeout_msg = f"Execution timed out after {RUN_TIMEOUT_SECONDS} seconds."
            stderr = f"{partial_stderr}\n{timeout_msg}".strip() if partial_stderr else timeout_msg
            return RunCodeResponse(
                stdout=partial_stdout,
                stderr=stderr,
                exit_code=124,
            )
