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
MAX_OUTPUT_BYTES = 100 * 1024  # 100 KB cap per stream (stdout / stderr)
READ_CHUNK_BYTES = 4096
TRUNCATED_NOTE = "\n... (output truncated at 100 KB)"
MEMORY_LIMIT = "512m"
CPU_LIMIT = "1"
PIDS_LIMIT = "64"
NON_ROOT_USER = "65534:65534"  # nobody:nogroup

# Allow at most 3 code-execution containers at once; others block and wait
_run_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)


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

            stdout_res: dict = {"bytes": b"", "truncated": False}
            stderr_res: dict = {"bytes": b"", "truncated": False}
            timed_out = False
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

                try:
                    exit_code = proc.wait(timeout=RUN_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    # Kill & remove the container first so its stdout/stderr EOF cleanly
                    _force_remove_container(container_name)
                    proc.kill()
                    proc.wait(timeout=5)
                    exit_code = 124

                t_out.join(timeout=5)
                t_err.join(timeout=5)

                stdout_text = _decode_stream(stdout_res)
                stderr_text = _decode_stream(stderr_res)
                if timed_out:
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
            except FileNotFoundError:
                return {
                    "stdout": "",
                    "stderr": "Docker is not installed or not in PATH. Code was not executed on the host.",
                    "exit_code": 127,
                }
            finally:
                # Guarantee no leftover container remains even after errors/interrupts
                _force_remove_container(container_name)
