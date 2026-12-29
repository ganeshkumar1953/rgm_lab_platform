# College Lab Platform (`rgm_lab_platform`)

A web platform for college CSE students to sign in, write Python programs in a dark-theme Monaco code editor, run them in an isolated Docker sandbox, submit experiments for faculty review, and download formatted A4 PDF lab records.

Currently includes:
- **Authentication & RBAC:** JWT login (`POST /login`, `GET /me`) with bcrypt password hashing, `admin`, `faculty`, and `student` roles, and a 5-minute lockout after 5 consecutive wrong passwords per `reg_no`. (Public self-registration is disabled.)
- **Admin & Classroom Management:** Admin-only APIs (`/admin/users`, `/admin/labs`, `/admin/batches`, `/admin/assignments`, `/admin/enrollments`, `/admin/experiments/{id}/scope`, `/admin/roster/preview`, `/admin/roster/import`, `/admin/allocations/pdf/preview`, `/admin/allocations/pdf/apply`) to manage labs, batches/sections, faculty assignments, student-batch enrollments, experiment scoping, CSV/XLSX roster imports, and two-step faculty allocation PDF imports.
- **Experiments, Drafts & Submissions:** Every new experiment requires a `lab_id` and `batch_id`. Faculty create, edit, review submissions (`approved` / `changes_requested` with comments), and view version history strictly within their assigned `(lab_id, batch_id)` pairs and enrolled students. Students see and submit only experiments belonging to their active batch enrollments (and active labs), can autosave private code drafts (`GET`/`PUT /experiments/{id}/draft`) separate from official submissions, and keep immutable version history. Legacy unscoped experiments (`lab_id` / `batch_id` is `NULL`) are preserved in the DB and hidden from students/faculty until an admin assigns them via `PATCH /admin/experiments/{id}/scope`.
- **Dataset Management & Execution Integration:** Authenticated upload, list, bounded preview, download, and delete (`POST`/`GET`/`DELETE /datasets`) for CSV, XLSX, JSON, and ZIP datasets (personal or experiment-scoped) with 10 MB size cap, filename sanitization, ZIP path-traversal/zip-bomb protection, and read-only `/datasets/<filename>` Docker mounts (`dataset_ids` on `POST /run` and `POST /experiments/{id}/submit`).
- **Docker ML Sandbox:** `POST /run` and `POST /experiments/{id}/submit` execute Python inside the local `rgm-lab-python:3.13` image (`numpy`, `pandas`, `matplotlib` headless via `Agg`, `seaborn`, `scikit-learn`, `scipy` — exact versions pinned in `backend/sandbox/requirements.txt`).
- **Lab Record PDF:** Individual A4 PDF export (`GET /record/pdf` for students, `GET /students/{student_id}/record/pdf` for self or assigned faculty) with Title, Certificate, Index (auto page ranges), and bordered Experiment pages using `experiment_date`. Blocked until at least one approved experiment exists and every approved experiment has a date.

## Sandbox Limits & Safety

- **No network access** (`--network none`), **non-root** user (`65534:65534`), **read-only** root filesystem and `/code` mount, small `noexec,nosuid` `/tmp` tmpfs (`64m`).
- **Resources:** `512 MB` RAM (no swap), `1` CPU core, `64` PIDs limit, `15s` wall-clock timeout, single-threaded BLAS/OpenMP.
- **Output cap:** `stdout` and `stderr` are streamed and capped at `100 KB` each (with a truncation note).
- **Concurrency, queue & cleanup:** Bounded in-memory execution queue with per-user round-robin fairness: max `3` concurrent containers (`EXEC_MAX_CONCURRENT`), max `20` waiting jobs (`EXEC_MAX_QUEUE_SIZE`), and max `2` active/queued jobs per user (`EXEC_MAX_ACTIVE_PER_USER`), rejecting overflow with HTTP `429`. Client disconnection or `POST /jobs/{id}/cancel` terminates and removes active containers. Containers are always removed after each run (including on timeout), and abandoned `lab-run-*` containers are cleaned up on server startup.
  - *In-memory queue limitations:* Queue state and job history are lost on server restart, and limits apply per backend process (run `uvicorn` with a single worker unless a distributed queue is added later).
- **Failure handling:** Never falls back to executing code on the host. Returns HTTP `503 Service Unavailable` when Docker is unavailable and never saves daemon errors as submissions.

## Database & Important Notes

- **SQLite integrity:** Foreign-key enforcement (`PRAGMA foreign_keys=ON`), `WAL` journal mode, and `busy_timeout=5000` are enabled on every SQLAlchemy connection.
- **Seed accounts are for local demo only:** the default faculty account (`FAC001` / `faculty123`) is seeded on startup. Students are imported via `backend/import_students.py` from `backend/students.csv` (gitignored). Do not use demo credentials in production.
- **JWT secret:** set `JWT_SECRET_KEY` in your environment for persistent sessions across restarts. If omitted, a random secret is generated per server start.

## Build the Sandbox Docker Image (required once)

Make sure Docker Desktop is running, then build the ML Python image:
```powershell
cd d:\College_Lab_Platform
docker build -t rgm-lab-python:3.13 backend\sandbox
```

## Run Locally (PowerShell)

Open two PowerShell terminals.

**Terminal 1 — Backend (`http://0.0.0.0:8000`):**
```powershell
cd d:\College_Lab_Platform\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

**Terminal 2 — Frontend (`http://0.0.0.0:5173`):**
```powershell
cd d:\College_Lab_Platform\frontend
npm run dev
```

Optional — set a persistent JWT secret before starting the backend:
```powershell
$env:JWT_SECRET_KEY = "replace-with-a-strong-random-secret"
```

Optional — import students from `backend\students.csv` (`reg_no,name[,password]`):
```powershell
cd d:\College_Lab_Platform\backend
.\.venv\Scripts\python.exe import_students.py
```

## Run Database Migrations (PowerShell)

Migrations run automatically on server startup, or can be invoked explicitly after backing up the database:
```powershell
cd d:\College_Lab_Platform\backend
.\.venv\Scripts\python.exe -c "from database import Base, engine; import models, main; Base.metadata.create_all(bind=engine); main._migrate_db()"
```

## Run Tests (PowerShell)

Make sure Docker Desktop is running first:
```powershell
cd d:\College_Lab_Platform
backend\.venv\Scripts\python.exe -m pytest backend\tests -v
```

## Backup and Restore (SQLite)

Create a safe, timestamped snapshot in `backups/` (works even while the backend is running, including in WAL mode):
```powershell
cd d:\College_Lab_Platform\backend
.\.venv\Scripts\python.exe backup.py
```

To restore from a backup file:
1. Stop the running backend server (`Ctrl+C`).
2. Copy the chosen backup file over `backend\lab_platform.db`:
   ```powershell
   Copy-Item d:\College_Lab_Platform\backups\lab_platform_YYYYMMDD_HHMMSS.db d:\College_Lab_Platform\backend\lab_platform.db -Force
   ```
3. Restart the backend server.
