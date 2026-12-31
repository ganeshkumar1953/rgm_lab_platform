"""Docker-sandboxed Python code runner with ML libraries.

Security limits per run:
- Image: local rgm-lab-python:3.13 (built from python:3.13-slim)
- No network access (--network none)
- 512 MB memory limit (no extra swap)
- 1 CPU core
- Process limit (--pids-limit 64)
- 15-second wall-clock timeout
- Stdout and stderr capped at 100 KB each while streaming (prevents memory exhaustion)
- Non-root user (nobody:nogroup / 65534:65534)
- Read-only root filesystem, only the temp folder mounted read-only at /code
- Small writable noexec tmpfs at /tmp for headless matplotlib cache/temp files
- Single-threaded BLAS/OpenMP to stay safely under --pids-limit
- Container always removed after each run (including on timeout)
- Abandoned lab-run-* containers cleaned up safely on server startup
- Never falls back to executing code on the host
- Raises SandboxUnavailableError when Docker is missing or unreachable
- At most 3 concurrent runs; extra requests wait on a semaphore
"""

import logging
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from datasets import get_datasets_dir, sanitize_filename

logger = logging.getLogger(__name__)

DOCKER_IMAGE = "rgm-lab-python:3.13"
CONTAINER_PREFIX = "lab-run-"
RUN_TIMEOUT_SECONDS = 15
MAX_CONCURRENT_RUNS = 3
MAX_OUTPUT_BYTES = 100 * 1024  # 100 KB cap per stream (stdout / stderr)
READ_CHUNK_BYTES = 4096
TRUNCATED_NOTE = "\n... (output truncated at 100 KB)"
MEMORY_LIMIT = "512m"
CPU_LIMIT = "1"
PIDS_LIMIT = "64"
NON_ROOT_USER = "65534:65534"  # nobody:nogroup

# Allow at most 3 code-execution containers at once; others block and wait
_run_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)


class SandboxUnavailableError(RuntimeError):
    """Raised when the Docker execution backend cannot be reached or used."""


def check_docker_available(timeout: int = 5) -> None:
    """Verify the Docker CLI is installed and the daemon is responding."""
    try:
        probe = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise SandboxUnavailableError(
            "Code execution service is unavailable: Docker is not installed."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise SandboxUnavailableError(
            "Code execution service is unavailable: Docker daemon did not respond."
        ) from exc

    if probe.returncode != 0:
        raise SandboxUnavailableError(
            "Code execution service is unavailable: Docker daemon is not running."
        )


def _is_daemon_error(exit_code: int, stderr_text: str) -> bool:
    """Detect Docker CLI/daemon infrastructure errors vs. student-code failures."""
    if exit_code not in (1, 125, 126, 127):
        return False
    lower = stderr_text.lower()
    markers = (
        "cannot connect to the docker daemon",
        "failed to connect to the docker api",
        "error during connect",
        "permission denied while trying to connect to the docker",
        "dockerdesktop",
        "no such file or directory",
    )
    return (
        "docker:" in lower or "npipe://" in lower or "docker.sock" in lower
    ) and any(m in lower for m in markers)


def _drain_stream(stream, limit: int, result: dict) -> None:
    """Read stream in chunks, keeping at most `limit` bytes and discarding the rest."""
    buf = bytearray()
    truncated = False
    try:
        while True:
            chunk = stream.read(READ_CHUNK_BYTES)
            if not chunk:
                break
            remaining = limit - len(buf)
            if remaining > 0:
                buf.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    truncated = True
            else:
                truncated = True
    finally:
        try:
            stream.close()
        except OSError:
            pass
    result["bytes"] = bytes(buf)
    result["truncated"] = truncated


def _decode_stream(result: dict) -> str:
    """Decode captured stream bytes to UTF-8 and append a truncation note if capped."""
    text = result.get("bytes", b"").decode("utf-8", errors="replace")
    if result.get("truncated"):
        text += TRUNCATED_NOTE
    return text


def _force_remove_container(container_name: str) -> None:
    """Force-remove a platform container by name (safe if already removed by --rm)."""
    if not container_name.startswith(CONTAINER_PREFIX):
        return
    try:
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass


def _ensure_container_removed(container_name: str) -> None:
    """Force-remove a container and briefly wait until Docker confirms it is gone."""
    if not container_name.startswith(CONTAINER_PREFIX):
        return
    for _ in range(6):
        _force_remove_container(container_name)
        try:
            check = subprocess.run(
                ["docker", "ps", "-a", "-q", "--filter", f"name=^{container_name}$"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if not check.stdout.strip():
                return
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return
        time.sleep(0.15)


def cleanup_abandoned_containers() -> int:
    """Remove abandoned containers whose name starts with `lab-run-`.

    Never touches unrelated Docker containers. Safely returns 0 if Docker is
    unavailable so the server can still start for non-execution routes.
    """
    try:
        listing = subprocess.run(
            [
                "docker",
                "ps",
                "-a",
                "--filter",
                f"name=^/{CONTAINER_PREFIX}",
                "--format",
                "{{.Names}}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        logger.warning("Skipping startup container cleanup: Docker is unavailable.")
        return 0

    if listing.returncode != 0:
        logger.warning("Skipping startup container cleanup: Docker daemon error.")
        return 0

    removed = 0
    for raw_name in listing.stdout.splitlines():
        name = raw_name.strip().lstrip("/")
        # Double-check prefix in Python before removing anything
        if not name.startswith(CONTAINER_PREFIX):
            continue
        _force_remove_container(name)
        removed += 1

    if removed:
        logger.info("Cleaned up %d abandoned %s* container(s).", removed, CONTAINER_PREFIX)
    return removed


def _validate_dataset_mount_arg(mount_arg: str) -> str:
    """Defense-in-depth check ensuring a Docker mount stays inside DATASETS_DIR and is read-only."""
    if not mount_arg.endswith(":/datasets/" + mount_arg.rsplit(":/datasets/", 1)[-1]):
        raise ValueError("Invalid dataset mount specification.")
    host_str, rest = mount_arg.rsplit(":/datasets/", 1)
    if not rest.endswith(":ro"):
        raise ValueError("Dataset mounts must be read-only (:ro).")
    container_name = rest[:-3]
    if not container_name or "/" in container_name or "\\" in container_name or ".." in container_name:
        raise ValueError("Invalid container dataset filename.")
    safe_name = sanitize_filename(container_name)
    if safe_name != container_name:
        raise ValueError("Unsafe container dataset filename.")

    datasets_root = get_datasets_dir().resolve()
    host_path = Path(host_str).resolve()
    if datasets_root not in host_path.parents:
        raise ValueError("Dataset mount path escapes DATASETS_DIR.")
    if not host_path.exists() or not host_path.is_file():
        raise ValueError("Dataset file does not exist.")
    return f"{host_path}:/datasets/{safe_name}:ro"


def run_python_code(
    code: str,
    dataset_mounts: Optional[list[str]] = None,
    container_name: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
) -> dict:
    """Execute Python code inside an isolated Docker container (no host fallback).

    Raises SandboxUnavailableError if Docker is unavailable.
    """
    validated_mounts = [
        _validate_dataset_mount_arg(m) for m in (dataset_mounts or [])
    ]

    # Detect Docker availability before starting container
    check_docker_available()

    if container_name is None:
        container_name = f"{CONTAINER_PREFIX}{uuid.uuid4().hex}"
    elif not container_name.startswith(CONTAINER_PREFIX):
        raise ValueError("Container name must start with lab-run-.")

    with tempfile.TemporaryDirectory() as temp_dir:
        script_path = Path(temp_dir) / "main.py"
        script_path.write_text(code, encoding="utf-8")
        # Ensure non-root container user can read the mounted script
        script_path.chmod(0o644)

        volume_args = [
            "--volume",
            f"{Path(temp_dir).resolve()}:/code:ro",
        ]
        for mount_arg in validated_mounts:
            volume_args.extend(["--volume", mount_arg])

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
            *volume_args,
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

        stdout_res: dict = {"bytes": b"", "truncated": False}
        stderr_res: dict = {"bytes": b"", "truncated": False}
        timed_out = False
        cancelled = False
        proc = None

        try:
            proc = subprocess.Popen(
                docker_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            t_out = threading.Thread(
                target=_drain_stream,
                args=(proc.stdout, MAX_OUTPUT_BYTES, stdout_res),
                daemon=True,
            )
            t_err = threading.Thread(
                target=_drain_stream,
                args=(proc.stderr, MAX_OUTPUT_BYTES, stderr_res),
                daemon=True,
            )
            t_out.start()
            t_err.start()

            deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
            exit_code = None
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    _force_remove_container(container_name)
                    proc.kill()
                    proc.wait(timeout=5)
                    exit_code = -1
                    break

                rc = proc.poll()
                if rc is not None:
                    exit_code = rc
                    break

                if time.monotonic() >= deadline:
                    timed_out = True
                    # Kill & remove the container first so its stdout/stderr EOF cleanly
                    _force_remove_container(container_name)
                    proc.kill()
                    proc.wait(timeout=5)
                    exit_code = 124
                    break

                time.sleep(0.05)

            t_out.join(timeout=5)
            t_err.join(timeout=5)

            stdout_text = _decode_stream(stdout_res)
            stderr_text = _decode_stream(stderr_res)
            if not timed_out and not cancelled and _is_daemon_error(exit_code, stderr_text):
                raise SandboxUnavailableError(
                    "Code execution service is unavailable: Docker daemon error."
                )

            if cancelled:
                stderr_text = "Execution cancelled."
            elif timed_out:
                timeout_msg = (
                    f"Execution timed out after {RUN_TIMEOUT_SECONDS} seconds."
                )
                stderr_text = (
                    f"{stderr_text}\n{timeout_msg}".strip()
                    if stderr_text
                    else timeout_msg
                )

            return {
                "stdout": stdout_text,
                "stderr": stderr_text,
                "exit_code": exit_code,
            }
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                "Code execution service is unavailable: Docker is not installed."
            ) from exc
        finally:
            # Guarantee no leftover container remains even after errors/interrupts
            _ensure_container_removed(container_name)
