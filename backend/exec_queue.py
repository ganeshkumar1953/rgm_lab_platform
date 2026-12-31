"""In-memory bounded execution queue with per-user fairness and cancellation.

Limitations of this in-memory design:
- Queue state and job history live only in process memory and are lost on server restart.
- Concurrency/queue limits apply per backend worker process; run uvicorn with a single
  worker (`--workers 1`) unless an external distributed queue is introduced later.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import threading
import time
from typing import Callable, Literal, Optional
import uuid

from runner import (
    CONTAINER_PREFIX,
    SandboxUnavailableError,
    _force_remove_container,
    run_python_code,
)

JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


def _load_backend_dotenv() -> None:
    """Load key=value pairs from backend/.env into os.environ if not already set."""
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


_load_backend_dotenv()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


DEFAULT_MAX_CONCURRENT = _env_int(
    "EXEC_MAX_CONCURRENT",
    _env_int("MAX_CONCURRENT_RUNS", 6),
)
DEFAULT_MAX_QUEUE_SIZE = _env_int("EXEC_MAX_QUEUE_SIZE", 20)
DEFAULT_MAX_ACTIVE_PER_USER = _env_int("EXEC_MAX_ACTIVE_PER_USER", 2)
DEFAULT_JOB_TTL_SECONDS = _env_int("EXEC_JOB_TTL_SECONDS", 3600)


class QueueFullError(RuntimeError):
    """Raised when the waiting queue has reached max_queue_size."""


class UserConcurrencyLimitError(RuntimeError):
    """Raised when a user already has max_active_per_user queued/running jobs."""


class JobConflictError(RuntimeError):
    """Raised when a job cannot transition (e.g. cancelling an already-finished job)."""


@dataclass
class ExecutionJob:
    """Tracks one sandboxed execution request through its lifecycle."""

    job_id: str
    user_id: int
    code: str
    dataset_mounts: list[str]
    container_name: str
    status: JobStatus = "queued"
    created_at: datetime = field(default_factory=_utc_now)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    result: Optional[dict] = None
    error: Optional[str] = None
    cancel_requested: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event)
    done_event: threading.Event = field(default_factory=threading.Event)
    _executed_once: bool = False


class ExecutionQueue:
    """Bounded, per-user fair execution queue backed by daemon worker threads."""

    def __init__(
        self,
        max_concurrent: Optional[int] = None,
        max_queue_size: Optional[int] = None,
        max_active_per_user: Optional[int] = None,
        job_ttl_seconds: Optional[int] = None,
        executor: Optional[Callable[..., dict]] = None,
    ) -> None:
        self.max_concurrent = (
            max_concurrent if max_concurrent is not None else DEFAULT_MAX_CONCURRENT
        )
        self.max_queue_size = (
            max_queue_size if max_queue_size is not None else DEFAULT_MAX_QUEUE_SIZE
        )
        self.max_active_per_user = (
            max_active_per_user
            if max_active_per_user is not None
            else DEFAULT_MAX_ACTIVE_PER_USER
        )
        self.job_ttl_seconds = (
            job_ttl_seconds if job_ttl_seconds is not None else DEFAULT_JOB_TTL_SECONDS
        )
        self._executor = executor or run_python_code

        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._jobs: dict[str, ExecutionJob] = {}
        # Round-robin per-user waiting queues prevent one user from starving others
        self._user_order: deque[int] = deque()
        self._user_queues: dict[int, deque[str]] = {}
        self._queued_count = 0
        self._running_count = 0
        self._shutdown = False
        self._workers: list[threading.Thread] = []
        self._start_workers()

    def ensure_started(self) -> None:
        """Restart worker threads if this queue was previously shut down."""
        with self._condition:
            if not self._shutdown:
                return
            self._shutdown = False
            self._workers = [w for w in self._workers if w.is_alive()]
            if not self._workers:
                self._start_workers()

    def _start_workers(self) -> None:
        for idx in range(self.max_concurrent):
            t = threading.Thread(
                target=self._worker_loop,
                name=f"exec-worker-{idx}",
                daemon=True,
            )
            t.start()
            self._workers.append(t)

    def _prune_expired_locked(self) -> None:
        now = time.time()
        cutoff_list = []
        for jid, job in self._jobs.items():
            if job.finished_at is not None:
                age = (datetime.now(timezone.utc).replace(tzinfo=None) - job.finished_at).total_seconds()
                if age > self.job_ttl_seconds:
                    cutoff_list.append(jid)
        for jid in cutoff_list:
            self._jobs.pop(jid, None)

    def _active_count_for_user_locked(self, user_id: int) -> int:
        return sum(
            1
            for job in self._jobs.values()
            if job.user_id == user_id and job.status in ("queued", "running")
        )

    def submit(
        self,
        user_id: int,
        code: str,
        dataset_mounts: Optional[list[str]] = None,
    ) -> ExecutionJob:
        """Enqueue a new execution job, enforcing user and global queue limits."""
        with self._condition:
            if self._shutdown:
                raise SandboxUnavailableError("Execution queue is shutting down.")

            self._prune_expired_locked()

            if self._active_count_for_user_locked(user_id) >= self.max_active_per_user:
                raise UserConcurrencyLimitError(
                    f"You already have {self.max_active_per_user} active or queued executions. "
                    "Please wait for one to finish."
                )

            if self._queued_count >= self.max_queue_size:
                raise QueueFullError(
                    f"Execution queue is full ({self.max_queue_size} waiting). Please try again shortly."
                )

            job_id = uuid.uuid4().hex
            container_name = f"{CONTAINER_PREFIX}{job_id}"
            job = ExecutionJob(
                job_id=job_id,
                user_id=user_id,
                code=code,
                dataset_mounts=list(dataset_mounts or []),
                container_name=container_name,
            )
            self._jobs[job_id] = job
            if user_id not in self._user_queues:
                self._user_queues[user_id] = deque()
                self._user_order.append(user_id)
            self._user_queues[user_id].append(job_id)
            self._queued_count += 1
            self._condition.notify()
            return job

    def _pop_next_job_locked(self) -> Optional[ExecutionJob]:
        """Pop the next queued job using per-user round-robin fairness."""
        while self._user_order:
            uid = self._user_order.popleft()
            uq = self._user_queues.get(uid)
            if not uq:
                self._user_queues.pop(uid, None)
                continue
            job_id = uq.popleft()
            if uq:
                self._user_order.append(uid)
            else:
                self._user_queues.pop(uid, None)

            job = self._jobs.get(job_id)
            if job is None or job.status != "queued" or job.cancel_requested:
                continue

            # Transition queued -> running exactly once under lock
            self._queued_count = max(0, self._queued_count - 1)
            job.status = "running"
            job.started_at = _utc_now()
            job._executed_once = True
            self._running_count += 1
            return job
        return None

    def _worker_loop(self) -> None:
        while True:
            with self._condition:
                while not self._shutdown:
                    job = self._pop_next_job_locked()
                    if job is not None:
                        break
                    self._condition.wait(timeout=0.5)
                else:
                    return

            try:
                res = self._executor(
                    job.code,
                    dataset_mounts=job.dataset_mounts,
                    container_name=job.container_name,
                    cancel_event=job.cancel_event,
                )
                with self._condition:
                    if job.cancel_requested or job.cancel_event.is_set():
                        job.status = "cancelled"
                        job.error = "Execution cancelled."
                    else:
                        job.status = "completed"
                        job.result = res
            except SandboxUnavailableError as exc:
                with self._condition:
                    job.status = "cancelled" if job.cancel_requested else "failed"
                    job.error = str(exc)
            except Exception as exc:
                with self._condition:
                    if job.cancel_requested or job.cancel_event.is_set():
                        job.status = "cancelled"
                        job.error = "Execution cancelled."
                    else:
                        job.status = "failed"
                        job.error = f"Execution failed: {exc}"
            finally:
                with self._condition:
                    self._running_count = max(0, self._running_count - 1)
                    job.finished_at = _utc_now()
                    job.done_event.set()
                    self._condition.notify_all()

    def cancel_job(self, job_id: str) -> Optional[ExecutionJob]:
        """Cancel a queued or running job safely and remove any container."""
        container_to_kill: Optional[str] = None
        with self._condition:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in ("completed", "failed", "cancelled"):
                raise JobConflictError(f"Job is already {job.status}.")

            job.cancel_requested = True
            job.cancel_event.set()

            if job.status == "queued":
                # Remove from user's waiting queue immediately so it never runs
                uq = self._user_queues.get(job.user_id)
                if uq and job_id in uq:
                    uq.remove(job_id)
                self._queued_count = max(0, self._queued_count - 1)
                job.status = "cancelled"
                job.error = "Execution cancelled."
                job.finished_at = _utc_now()
                job.done_event.set()
                self._condition.notify_all()
                return job

            # Running job: force-remove container outside lock
            container_to_kill = job.container_name

        if container_to_kill:
            _force_remove_container(container_to_kill)
        return job

    def get_job(self, job_id: str) -> Optional[ExecutionJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def get_queue_position(self, job_id: str) -> Optional[int]:
        """Return 1-indexed approximate queue position for a queued job, else None."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != "queued":
                return None
            pos = 0
            # Simulate round-robin order without mutating state
            temp_order = deque(self._user_order)
            temp_queues = {uid: deque(q) for uid, q in self._user_queues.items()}
            while temp_order:
                uid = temp_order.popleft()
                uq = temp_queues.get(uid)
                if not uq:
                    continue
                jid = uq.popleft()
                if uq:
                    temp_order.append(uid)
                pos += 1
                if jid == job_id:
                    return pos
            return None

    def get_status_snapshot(self) -> dict:
        with self._lock:
            return {
                "running_count": self._running_count,
                "queued_count": self._queued_count,
                "max_concurrent": self.max_concurrent,
                "max_queue_size": self.max_queue_size,
                "max_active_per_user": self.max_active_per_user,
            }

    def shutdown(self) -> None:
        """Cancel waiting/running jobs and stop worker threads."""
        containers: list[str] = []
        with self._condition:
            self._shutdown = True
            for job in self._jobs.values():
                if job.status == "queued":
                    job.cancel_requested = True
                    job.cancel_event.set()
                    job.status = "cancelled"
                    job.error = "Server shutting down."
                    job.finished_at = _utc_now()
                    job.done_event.set()
                elif job.status == "running":
                    job.cancel_requested = True
                    job.cancel_event.set()
                    containers.append(job.container_name)
            self._user_order.clear()
            self._user_queues.clear()
            self._queued_count = 0
            self._condition.notify_all()
        for cname in containers:
            _force_remove_container(cname)


execution_queue = ExecutionQueue()
