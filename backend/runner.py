"""Shared Python subprocess code runner (5s timeout, temp directory cleanup)."""

import subprocess
import sys
import tempfile
from pathlib import Path

# Maximum execution time (in seconds) for submitted Python code
RUN_TIMEOUT_SECONDS = 5


def _to_text(value: str | bytes | None) -> str:
    """Safely convert subprocess stdout/stderr (str, bytes, or None) to text."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_python_code(code: str) -> dict:
    """Execute Python code in a temporary directory and return stdout, stderr, exit_code."""
    with tempfile.TemporaryDirectory() as temp_dir:
        script_path = Path(temp_dir) / "main.py"
        script_path.write_text(code, encoding="utf-8")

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
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "exit_code": result.returncode,
            }
        except subprocess.TimeoutExpired as exc:
            # Return any output printed before timeout plus a clear error message
            partial_stdout = _to_text(exc.stdout)
            partial_stderr = _to_text(exc.stderr)
            timeout_msg = f"Execution timed out after {RUN_TIMEOUT_SECONDS} seconds."
            stderr = (
                f"{partial_stderr}\n{timeout_msg}".strip()
                if partial_stderr
                else timeout_msg
            )
            return {
                "stdout": partial_stdout,
                "stderr": stderr,
                "exit_code": 124,
            }
