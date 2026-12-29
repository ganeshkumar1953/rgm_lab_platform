"""Docker-sandboxed Python code runner with ML libraries.

Security limits per run:
- Image: local rgm-lab-python:3.13 (built from python:3.13-slim)
- No network access (--network none)
- 512 MB memory limit (no extra swap)
- 1 CPU core
- Process limit (--pids-limit 64)
- 15-second wall-clock timeout
- Non-root user (nobody:nogroup / 65534:65534)
- Read-only root filesystem, only the temp folder mounted read-only at /code
- Small writable noexec tmpfs at /tmp for headless matplotlib cache/temp files
- Single-threaded BLAS/OpenMP to stay safely under --pids-limit
- Container always removed after each run (including on timeout)
- Never falls back to executing code on the host
- At most 3 concurrent runs; extra requests wait on a semaphore
"""

import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

DOCKER_IMAGE = "rgm-lab-python:3.13"
RUN_TIMEOUT_SECONDS = 15
MAX_CONCURRENT_RUNS = 3
MEMORY_LIMIT = "512m"
CPU_LIMIT = "1"
PIDS_LIMIT = "64"
NON_ROOT_USER = "65534:65534"  # nobody:nogroup

# Allow at most 3 code-execution containers at once; others block and wait
_run_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)


def _to_text(value: str | bytes | None) -> str:
    """Safely convert subprocess stdout/stderr (str, bytes, or None) to text."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _force_remove_container(container_name: str) -> None:
    """Force-remove a container by name (safe if already removed by --rm)."""
    try:
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass


def run_python_code(code: str) -> dict:
    """Execute Python code inside an isolated Docker container (no host fallback)."""
    # Wait here if 3 containers are already running
    with _run_semaphore:
        container_name = f"lab-run-{uuid.uuid4().hex}"

        with tempfile.TemporaryDirectory() as temp_dir:
            script_path = Path(temp_dir) / "main.py"
            script_path.write_text(code, encoding="utf-8")
            # Ensure non-root container user can read the mounted script
            script_path.chmod(0o644)

            docker_cmd = [
                "docker",
                "run",
                "--rm",
                "--name",
                container_name,
                "--network",
                "none",
                "--memory",
                MEMORY_LIMIT,
                "--memory-swap",
                MEMORY_LIMIT,
                "--cpus",
                CPU_LIMIT,
                "--pids-limit",
                PIDS_LIMIT,
                "--user",
                NON_ROOT_USER,
                "--read-only",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,size=64m",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--volume",
                f"{Path(temp_dir).resolve()}:/code:ro",
                "--workdir",
                "/code",
                "-e",
                "PYTHONDONTWRITEBYTECODE=1",
                "-e",
                "MPLBACKEND=Agg",
                "-e",
                "MPLCONFIGDIR=/tmp/matplotlib",
                "-e",
                "HOME=/tmp",
                "-e",
                "OPENBLAS_NUM_THREADS=1",
                "-e",
                "OMP_NUM_THREADS=1",
                "-e",
                "MKL_NUM_THREADS=1",
                DOCKER_IMAGE,
                "python",
                "-u",
                "/code/main.py",
            ]

            try:
                result = subprocess.run(
                    docker_cmd,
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
                partial_stdout = _to_text(exc.stdout)
                partial_stderr = _to_text(exc.stderr)
                timeout_msg = (
                    f"Execution timed out after {RUN_TIMEOUT_SECONDS} seconds."
                )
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
            except FileNotFoundError:
                return {
                    "stdout": "",
                    "stderr": "Docker is not installed or not in PATH. Code was not executed on the host.",
                    "exit_code": 127,
                }
            finally:
                # Guarantee no leftover container remains even after errors/interrupts
                _force_remove_container(container_name)
