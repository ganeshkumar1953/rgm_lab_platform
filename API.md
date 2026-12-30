# College Lab Platform API Reference

Base URL: `http://<host>:8000` (local: `http://localhost:8000`)

All protected endpoints require the header:
```http
Authorization: Bearer <access_token>
```

Error responses use FastAPI's standard JSON format:
```json
{ "detail": "Error message" }
```

Common status codes:
- `401 Unauthorized` — missing, invalid, or expired JWT, or invalid login credentials
- `403 Forbidden` — authenticated user does not have the required role
- `404 Not Found` — requested resource does not exist
- `422 Unprocessable Content` — request body validation error (including oversized fields)
- `429 Too Many Requests` — login locked after 5 consecutive wrong passwords, or execution queue / per-user concurrency limit reached
- `503 Service Unavailable` — Docker execution backend is unavailable (never falls back to host execution)

Request size limits:
- `code`: max `100,000` characters (`POST /run`, `POST /experiments/{experiment_id}/submit`)
- `result`: max `20,000` characters (`POST /experiments/{experiment_id}/submit`)
- `description` / `algorithm`: max `20,000` characters (`POST /experiments`)
- `aim` / `comment`: max `5,000` characters (`POST /experiments`, `PATCH /submissions/{submission_id}/review`)
- `title`: max `200` characters, `reg_no`: max `50`, `password`: max `128`

---

## Authentication

### `POST /login`
- **Role:** Public (no token required)
- **Notes:** After 5 consecutive wrong passwords for the same `reg_no`, login for that `reg_no` is locked for 5 minutes and returns `429 Too Many Requests`. A successful login resets the failure counter. Default token lifetimes (`expires_in`) by role: `student` = `5 hours` (`18000s`), `faculty` = `4 hours` (`14400s`), `admin` = `30 minutes` (`1800s`).
- **Request:**
  ```json
  {
    "reg_no": "24091A0579",
    "password": "student123"
  }
  ```
- **Response (`200 OK`):**
  ```json
  {
    "access_token": "<jwt>",
    "token_type": "bearer",
    "expires_in": 18000,
    "requires_2fa_setup": false
  }
  ```
- **Errors:**
  - `401 Unauthorized` — `Invalid registration number or password`
  - `429 Too Many Requests` — `Too many failed login attempts. Login is locked for this registration number. Try again in ...`

### `GET /me`
- **Role:** Any authenticated user (`student` or `faculty`)
- **Request:** None
- **Response (`200 OK`):**
  ```json
  {
    "id": 2,
    "name": "Arun Kumar",
    "reg_no": "24091A0579",
    "role": "student"
  }
  ```

---

## Code Runner

### `POST /run`
- **Role:** Any authenticated user (`admin`, `faculty`, or `student`)
- **Notes:** Executes Python code in the isolated Docker image `rgm-lab-python:3.13` (`numpy`, `pandas`, `matplotlib` headless `Agg`, `seaborn`, `scikit-learn`, `scipy`; no network, `512 MB` memory, `1` CPU, `64` PIDs, `15s` timeout, non-root `65534:65534`, read-only root & `/code` mount, `64 MB` `noexec,nosuid` `/tmp` tmpfs). `stdout` and `stderr` are streamed and capped at `100 KB` each (with `\n... (output truncated at 100 KB)` appended when truncated). Max `3` concurrent runs; abandoned `lab-run-*` containers are cleaned up on startup.
- **Optional Datasets:** Pass `dataset_ids` (up to `20` IDs) to mount authorized personal or experiment datasets read-only at `/datasets/<original_filename>` inside the container. Duplicate filenames in the same run are rejected (`400`).
- **Request:**
  ```json
  {
    "language": "python",
    "code": "import pandas as pd\nprint(len(pd.read_csv('/datasets/data.csv')))",
    "dataset_ids": [1]
  }
  ```
- **Response (`200 OK`):**
  ```json
  {
    "stdout": "hello\n",
    "stderr": "",
    "exit_code": 0
  }
  ```
  - On timeout: `exit_code` is `124` and `stderr` includes `Execution timed out after 15 seconds.`
- **Errors:**
  - `400 Bad Request` — duplicate dataset filename in the same run
  - `403 Forbidden` — unauthorized dataset ID
  - `404 Not Found` — dataset ID does not exist or file missing
  - `409 Conflict` — execution was cancelled while queued or running
  - `422 Unprocessable Content` — unsupported language, >20 dataset IDs, invalid dataset ID, or `code` exceeds `100,000` characters
  - `429 Too Many Requests` — waiting queue full (`EXEC_MAX_QUEUE_SIZE`, default `20`) or per-user active job limit reached (`EXEC_MAX_ACTIVE_PER_USER`, default `2`)
  - `503 Service Unavailable` — Docker is not installed, not running, or unreachable (never falls back to host execution)

### `GET /queue/status`
- **Role:** Any authenticated user
- **Response (`200 OK`):** `{ running_count, queued_count, max_concurrent, max_queue_size, max_active_per_user }`

### `GET /jobs/{job_id}`
- **Role:** Job owner or `admin`
- **Response (`200 OK`):** `{ job_id, status, queue_position, created_at, started_at, finished_at, error, result }` (`status`: `queued`, `running`, `completed`, `failed`, `cancelled`).
- **Errors:** `403 Forbidden` for other users; `404 Not Found` if job does not exist or expired.

### `POST /jobs/{job_id}/cancel`
- **Role:** Job owner or `admin`
- **Notes:** Cancels a `queued` job immediately (never executes) or kills/removes the `lab-run-*` container for a `running` job.
- **Response (`200 OK`):** Updated `JobStatusOut` (`status: "cancelled"`).
- **Errors:** `403 Forbidden` for other users; `404 Not Found` if missing; `409 Conflict` if already finished.

---

## Experiments

### `GET /experiments`
- **Role:** Any authenticated user (`admin`, `faculty`, or `student`)
- **Notes:**
  - **Students:** see only experiments scoped to an active `batch_id` in their active enrollments and an active `lab_id`. Receive their own submission status/comment/date (`submission_count` is `null`).
  - **Faculty:** see only experiments scoped to an active `(lab_id, batch_id)` pair in their active faculty assignments (with active lab and batch). Receive `submission_count` scoped to assigned students in that batch (student-specific fields are `null`).
  - **Admin:** sees all experiments, including legacy unscoped experiments (`lab_id: null` or `batch_id: null`).
- **Request:** None
- **Response (`200 OK`):** Array of experiment summaries:
  ```json
  [
    {
      "id": 1,
      "number": 1,
      "title": "Simple Linear Regression (Standard Library)",
      "aim": "...",
      "description": "...",
      "algorithm": "...",
      "experiment_date": "2026-07-02",
      "lab_id": 1,
      "batch_id": 1,
      "created_at": "2026-12-29T08:30:00",
      "my_status": "approved",
      "my_faculty_comment": "Good work",
      "my_submitted_at": "2026-12-29T09:00:00",
      "submission_count": null
    }
  ]
  ```
  - `my_status` is one of: `"not_started"`, `"submitted"`, `"approved"`, `"changes_requested"`.

### `GET /experiments/{experiment_id}`
- **Role:** Any authenticated user (`admin`, `faculty`, or `student`)
- **Notes:** Students receive only their own `my_submission` (or `null`). Faculty and admin receive `my_submission: null`. Unscoped legacy experiments (`lab_id` or `batch_id` is `null`) and out-of-scope experiments return `403 Forbidden` for students and faculty.
- **Request:** None
- **Response (`200 OK`):**
  ```json
  {
    "id": 1,
    "number": 1,
    "title": "Simple Linear Regression (Standard Library)",
    "aim": "...",
    "description": "...",
    "algorithm": "...",
    "experiment_date": "2026-07-02",
    "lab_id": 1,
    "batch_id": 1,
    "created_at": "2026-12-29T08:30:00",
    "my_submission": {
      "id": 1,
      "experiment_id": 1,
      "student_id": 2,
      "code": "print('hi')",
      "output": "hi\n",
      "stderr": "",
      "exit_code": 0,
      "result": "Observed output matches expected result.",
      "status": "approved",
      "faculty_comment": "Good work",
      "submitted_at": "2026-12-29T09:00:00",
      "reviewed_at": "2026-12-29T09:30:00"
    }
  }
  ```
- **Errors:** `403 Forbidden` if unscoped/out of scope; `404 Not Found` if experiment does not exist.

### `POST /experiments`
- **Role:** `faculty` only
- **Notes:** Accepts `lab_id` and `batch_id` (both must exist and be active, and the faculty member must hold an active assignment for that pair). If both are omitted and the faculty member has **exactly one** active `(lab_id, batch_id)` assignment, that assignment is used automatically.
- **Request:**
  ```json
  {
    "number": 3,
    "title": "Decision Tree Basics",
    "aim": "...",
    "description": "...",
    "algorithm": "...",
    "experiment_date": "2026-07-16",
    "lab_id": 1,
    "batch_id": 1
  }
  ```
- **Response (`201 Created`):** `ExperimentDetailOut` object (`my_submission: null`).
- **Errors:** `400 Bad Request` if `number` already exists, lab/batch is inactive, only one of `lab_id`/`batch_id` is supplied, or multiple active assignments exist when omitted; `403 Forbidden` for students, unassigned `(lab_id, batch_id)`, or no active assignments; `404 Not Found` if lab or batch does not exist.

### `PATCH /experiments/{experiment_id}`
- **Role:** `faculty` only
- **Notes:** Faculty must be actively assigned to the experiment's `(lab_id, batch_id)` pair. Unscoped legacy experiments return `403 Forbidden`.
- **Request:**
  ```json
  {
    "experiment_date": "2026-07-20"
  }
  ```
- **Response (`200 OK`):** Updated `ExperimentDetailOut` object (`my_submission: null`).
- **Errors:** `403 Forbidden` for students or unscoped/out-of-scope experiments; `404 Not Found` if experiment does not exist.

---

## Private Student Drafts

### `GET /experiments/{experiment_id}/draft`
- **Role:** `student` only (must have active batch/lab access to the experiment)
- **Notes:** Returns only the logged-in student's own private draft (`null` if no draft has been saved yet). Completely separate from official submissions and submission versions. Faculty and admin users receive `403 Forbidden`.
- **Response (`200 OK`):** `DraftOut` object or `null`:
  ```json
  {
    "id": 1,
    "experiment_id": 1,
    "student_id": 2,
    "code": "print('wip')",
    "result": "",
    "created_at": "2026-12-29T08:45:00",
    "updated_at": "2026-12-29T08:46:12"
  }
  ```
- **Errors:** `403 Forbidden` for faculty/admin or inaccessible/unscoped experiments; `404 Not Found` if experiment does not exist.

### `PUT /experiments/{experiment_id}/draft`
- **Role:** `student` only (must have active batch/lab access to the experiment)
- **Notes:** Autosave-friendly upsert of the student's private `code` and `result` draft. Updates `updated_at` without executing code or creating/modifying any `submissions` or `submission_versions` row.
- **Request:**
  ```json
  {
    "code": "print('wip')",
    "result": "Draft notes"
  }
  ```
- **Response (`200 OK`):** `DraftOut` object.
- **Errors:** `403 Forbidden` for faculty/admin or inaccessible/unscoped experiments; `404 Not Found` if experiment does not exist; `422 Unprocessable Content` if `code` (>100,000 chars) or `result` (>20,000 chars) exceeds limits.

---

## Submissions

### `POST /experiments/{experiment_id}/submit`
- **Role:** `student` only
- **Notes:** Runs `code` on the server (via Docker sandbox), stores server-captured `output`/`stderr`/`exit_code`, `result`, and timestamp. Optional `dataset_ids` (up to `20`) mount authorized personal datasets or datasets belonging to `experiment_id` read-only at `/datasets/<original_filename>`. Resubmitting updates the student's existing row and resets `status` to `"submitted"`, clearing `faculty_comment` and `reviewed_at`.
- **Request:**
  ```json
  {
    "code": "print('hello')",
    "result": "Program printed hello successfully.",
    "dataset_ids": []
  }
  ```
- **Response (`200 OK`):**
  ```json
  {
    "id": 1,
    "experiment_id": 1,
    "student_id": 2,
    "code": "print('hello')",
    "output": "hello\n",
    "stderr": "",
    "exit_code": 0,
    "result": "Program printed hello successfully.",
    "status": "submitted",
    "faculty_comment": "",
    "submitted_at": "2026-12-29T09:00:00",
    "reviewed_at": null
  }
  ```
- **Errors:** `404 Not Found` if experiment does not exist; `403 Forbidden` for faculty; `422 Unprocessable Content` if `code` or `result` exceeds size limits; `503 Service Unavailable` if Docker is unavailable (no submission or version is saved).

### `GET /submissions`
- **Role:** `faculty` only
- **Query Params:** `experiment_id` (optional integer filter)
- **Request:** None
- **Response (`200 OK`):** Array of submissions ordered newest first:
  ```json
  [
    {
      "id": 1,
      "experiment_id": 1,
      "student_id": 2,
      "code": "print('hello')",
      "output": "hello\n",
      "stderr": "",
      "exit_code": 0,
      "result": "Program printed hello successfully.",
      "status": "submitted",
      "faculty_comment": "",
      "submitted_at": "2026-12-29T09:00:00",
      "reviewed_at": null,
      "experiment_number": 1,
      "experiment_title": "Simple Linear Regression (Standard Library)",
      "student_name": "Arun Kumar",
      "student_reg_no": "24091A0579"
    }
  ]
  ```
- **Errors:** `403 Forbidden` for students.

### `PATCH /submissions/{submission_id}/review`
- **Role:** `faculty` only
- **Notes:** Saves the review status and comment on both the active submission and its latest saved version.
- **Request:**
  ```json
  {
    "status": "approved",
    "comment": "Good work!"
  }
  ```
  - `status` must be `"approved"` or `"changes_requested"`.
- **Response (`200 OK`):** Updated submission object (same shape as `POST /experiments/{experiment_id}/submit`).
- **Errors:** `404 Not Found` if submission does not exist; `403 Forbidden` for students.

### `GET /experiments/{experiment_id}/versions`
- **Role:** Any authenticated user (`student` sees own versions only; `faculty` sees all students' versions)
- **Request:** None
- **Response (`200 OK`):** Array of submission versions ordered by `student_id ASC, version_number DESC`:
  ```json
  [
    {
      "id": 2,
      "submission_id": 1,
      "experiment_id": 1,
      "experiment_number": 1,
      "experiment_title": "Simple Linear Regression (Standard Library)",
      "student_id": 2,
      "student_name": "Arun Kumar",
      "student_reg_no": "24091A0579",
      "version_number": 2,
      "code": "print('v2')",
      "output": "v2\n",
      "stderr": "",
      "exit_code": 0,
      "result": "Updated result.",
      "status": "approved",
      "faculty_comment": "Good work!",
      "submitted_at": "2026-12-29T09:15:00",
      "reviewed_at": "2026-12-29T09:30:00"
    }
  ]
  ```
- **Errors:** `404 Not Found` if experiment does not exist.

### `GET /submissions/{submission_id}/versions`
- **Role:** Any authenticated user (`student`: own submission only; `faculty`: any submission)
- **Request:** None
- **Response (`200 OK`):** Array of `SubmissionVersionOut` objects for that submission, ordered newest first (`version_number DESC`).
- **Errors:** `403 Forbidden` if a student requests another student's submission; `404 Not Found` if submission does not exist.

---

## Datasets

Secure dataset management for students, faculty, and admins (`DATASETS_DIR`, default `backend/datasets/`).

Allowed formats: `.csv` (UTF-8 with header), `.xlsx`, `.json`, `.zip`. Max upload size: `10 MB`.
Security controls:
- Filenames are sanitized; files are stored under randomized UUID paths (`u_<owner_id>/<uuid><ext>`) with SHA-256 checksums.
- ZIP uploads reject `..` path-traversal, absolute paths, Windows drive letters, symlinks, corrupt entries, >`500` entries, and >`50 MB` uncompressed size.
- `backend/datasets.py` provides `get_dataset_mount_spec(...)` for read-only Docker container mounts (`:/datasets/<filename>:ro`).

Access rules:
- **Personal datasets (`experiment_id` omitted):** strictly owner-only for upload, list, preview, download, and delete.
- **Experiment datasets (`experiment_id` provided):** requires active lab/batch access to the experiment. Students can read faculty/admin-shared datasets for their accessible experiments (never another student's); faculty can read datasets for their assigned experiments/students; only the owner or an admin can delete.

Endpoints:
- `POST /datasets` (`201 Created`): `multipart/form-data` with `file` and optional `experiment_id` → `DatasetOut`.
- `GET /datasets` (`200 OK`): optional `?experiment_id=&scope=personal|experiment` → array of `DatasetOut`.
- `GET /datasets/{dataset_id}/preview` (`200 OK`): → `DatasetPreviewOut` (up to 20 rows/items for CSV/XLSX/JSON, up to 100 entries for ZIP).
- `GET /datasets/{dataset_id}/download` (`200 OK`): binary file download with sanitized `filename`.
- `DELETE /datasets/{dataset_id}` (`204 No Content`): owner or admin only; removes DB record and file from disk.

---

## Record PDF

### `GET /record/pdf`
- **Role:** `student` only
- **Notes:** Generates an A4 PDF containing Title, Certificate, Index, and one bordered section per approved experiment (ordered by experiment number) using each experiment's `experiment_date`.
- **Request:** None
- **Response (`200 OK`):** Binary PDF (`Content-Type: application/pdf`, `Content-Disposition: attachment; filename="lab_record_<reg_no>.pdf"`).
- **Errors:**
  - `400 Bad Request` — student has 0 approved experiments
  - `400 Bad Request` — one or more approved experiments are missing `experiment_date`
  - `403 Forbidden` — faculty users

### `GET /students/{student_id}/record/pdf`
- **Role:** `student` (own `student_id` only) or assigned `faculty` only (student must be actively enrolled in an active batch assigned to that faculty member for an active lab).
- **Request:** None
- **Response (`200 OK`):** Binary PDF (`Content-Type: application/pdf`, `Content-Disposition: attachment; filename="lab_record_<reg_no>.pdf"`).
- **Errors:**
  - `400 Bad Request` — student has 0 approved experiments or missing `experiment_date`
  - `403 Forbidden` — student requesting another student's record, faculty not assigned to the student's batch, or admin users
  - `404 Not Found` — student does not exist

---

## Admin & Classroom Management

All `/admin/*` endpoints require an authenticated user with role `admin`. Non-admin users receive `403 Forbidden`.

### `GET /admin/users`
- **Role:** `admin` only
- **Query Params:** `role` (optional: `admin`, `faculty`, or `student`)
- **Response (`200 OK`):** Array of `UserOut` objects (`id`, `name`, `reg_no`, `role`).

### Labs

- `POST /admin/labs` (`201 Created`): body `{ code, name, branch, year, semester, academic_year }` → `LabOut`. `code` is normalized to uppercase; duplicate code returns `400`.
- `GET /admin/labs` (`200 OK`): optional `?active_only=true|false` → array of `LabOut`.
- `GET /admin/labs/{lab_id}` (`200 OK`): → `LabOut` (`404` if missing).
- `PATCH /admin/labs/{lab_id}` (`200 OK`): partial body `{ code?, name?, branch?, year?, semester?, academic_year?, is_active? }` → `LabOut`.
- `DELETE /admin/labs/{lab_id}` (`204 No Content`): `409 Conflict` if referenced by faculty assignments.

### Batches / Sections

- `POST /admin/batches` (`201 Created`): body `{ name, branch, year, semester, academic_year }` → `BatchOut`. Duplicate `(name, academic_year)` returns `400`.
- `GET /admin/batches` (`200 OK`): optional `?active_only=true|false` → array of `BatchOut`.
- `GET /admin/batches/{batch_id}` (`200 OK`): → `BatchOut` (`404` if missing).
- `PATCH /admin/batches/{batch_id}` (`200 OK`): partial body `{ name?, branch?, year?, semester?, academic_year?, is_active? }` → `BatchOut`.
- `DELETE /admin/batches/{batch_id}` (`204 No Content`): `409 Conflict` if referenced by faculty assignments or student enrollments.

### Faculty Assignments

- `POST /admin/assignments` (`201 Created`): body `{ faculty_id, lab_id, batch_id }` → `FacultyAssignmentOut`. Requires valid `faculty` user and active lab/batch (`400`/`404`); duplicate returns `400`.
- `GET /admin/assignments` (`200 OK`): optional `?faculty_id=&lab_id=&batch_id=&active_only=` → array of `FacultyAssignmentOut`.
- `PATCH /admin/assignments/{assignment_id}` (`200 OK`): partial body `{ faculty_id?, lab_id?, batch_id?, is_active? }` → `FacultyAssignmentOut`.
- `DELETE /admin/assignments/{assignment_id}` (`204 No Content`).

### Student Enrollments

- `POST /admin/enrollments` (`201 Created`): body `{ student_id, batch_id }` → `StudentEnrollmentOut`. Requires valid `student` user and active batch (`400`/`404`); duplicate `(student_id, batch_id)` returns `400`.
- `GET /admin/enrollments` (`200 OK`): optional `?student_id=&batch_id=&active_only=` → array of `StudentEnrollmentOut`.
- `PATCH /admin/enrollments/{enrollment_id}` (`200 OK`): partial body `{ batch_id?, is_active? }` → `StudentEnrollmentOut`.
- `DELETE /admin/enrollments/{enrollment_id}` (`204 No Content`).

### Experiment Scoping (Admin)

- `PATCH /admin/experiments/{experiment_id}/scope` (`200 OK`): body `{ lab_id, batch_id }` → `ExperimentDetailOut`. Assigns or updates an experiment's lab and batch (used to migrate legacy unscoped experiments where `lab_id` / `batch_id` are `null`). Requires both lab and batch to exist (`404`) and be active (`400`).

### Student Roster Import (Admin)

Accepts `multipart/form-data` with:
- `file` (required): `.csv` (UTF-8) or `.xlsx` file, max `5 MB`, max `5,000` data rows.
  - Required columns (case-insensitive): `reg_no`, `name`.
  - Optional columns: `password` (6–128 chars; defaults to `STUDENT_DEFAULT_PASSWORD`), `batch_id`, `batch_name`.
- `batch_id` (optional form field): default active target batch for rows without a row-level `batch_id` / `batch_name`.

Validation & safety rules:
- `reg_no` is trimmed, uppercased, max `50` chars, matching `^[A-Z0-9][A-Z0-9_-]*$`.
- Duplicate `reg_no` rows within the same file fail after the first occurrence.
- Existing student accounts are **never duplicated or overwritten**; if a target batch is provided and they are not yet enrolled, they are enrolled (`action: "enroll_existing"`). If already enrolled (active or inactive), the row is `skipped`.
- Registration numbers belonging to existing `admin` or `faculty` accounts fail.
- Missing, inactive, or ambiguous batches fail only the affected row (a missing/inactive form-level default `batch_id` fails immediately with `404`/`400`).

Endpoints:
- `POST /admin/roster/preview` (`200 OK`): validates and returns a dry-run `RosterImportResponse` (`mode: "preview"`) without modifying the database.
- `POST /admin/roster/import` (`200 OK`): validates and imports valid students and batch enrollments, returning `RosterImportResponse` (`mode: "import"`).

Response (`RosterImportResponse`):
```json
{
  "filename": "roster.csv",
  "mode": "import",
  "total_rows": 3,
  "successful_count": 2,
  "skipped_count": 1,
  "failed_count": 0,
  "created_users_count": 1,
  "enrolled_count": 2,
  "records": [
    {
      "row_number": 2,
      "reg_no": "24091A0590",
      "name": "Asha Rani",
      "batch_id": 1,
      "batch_name": "CSE-A",
      "status": "successful",
      "action": "create_and_enroll",
      "reason": "Created student and enrolled in batch 'CSE-A'."
    }
  ]
}
```
- **Errors:** `400 Bad Request` for unsupported file type, empty/corrupt file, missing required columns, oversized file, >5,000 rows, or inactive default `batch_id`; `404 Not Found` if default `batch_id` does not exist; `403 Forbidden` for non-admin users.

### Faculty Allocation PDF Import (Admin)

Two-step workflow requiring explicit Admin confirmation before modifying assignments or enrollments. Uses `pypdfium2` for selectable text extraction (scanned/image-only PDFs return a warning and require OCR).

- `POST /admin/allocations/pdf/preview` (`200 OK`): `multipart/form-data` with `file` (`.pdf`, max `10 MB`), `lab_id`, and `batch_id`. Extracts student registration numbers and faculty references (inline `reg_no`/name or section headers like `Faculty: FAC001`) and matches them against existing `student` and `faculty` accounts without modifying the database.
  - Classifies each record as: `valid`, `unmatched`, `duplicate`, or `ambiguous`.
  - Returns `AllocationPdfPreviewResponse` with `pages_scanned`, `extracted_text_length`, counts, `warnings`, and per-record `records`.
- `POST /admin/allocations/pdf/apply` (`200 OK`): JSON body:
  ```json
  {
    "lab_id": 1,
    "batch_id": 1,
    "confirm": true,
    "mappings": [
      { "student_id": 2, "faculty_id": 1 }
    ]
  }
  ```
  - Rejects `confirm: false` with `400 Bad Request`.
  - Idempotently creates `faculty_assignments` and `student_enrollments` for confirmed valid pairs while preserving existing active or inactive records.
  - Returns `AllocationPdfApplyResponse` (`assignments_created`, `assignments_skipped`, `enrollments_created`, `enrollments_skipped`, `failed_count`, `records`).

---

## Scoping Rules & Legacy Experiment Policy

1. **Legacy unscoped experiments (`lab_id IS NULL OR batch_id IS NULL`):** Preserved in the database during migration without inventing fake assignments, but **hidden** from students and faculty (`403 Forbidden` on direct access) until an admin explicitly assigns them via `PATCH /admin/experiments/{experiment_id}/scope`. Admins can still view them via `GET /experiments`.
2. **Students:** Can view, submit, and inspect version history only for experiments whose `batch_id` is in their active enrollments and whose `lab_id` is active.
3. **Faculty:** Access is restricted to **both**:
   - experiments in an active `(lab_id, batch_id)` pair from their active faculty assignments (with active lab and batch), AND
   - students actively enrolled in an active batch assigned to that faculty member.
   Applies to `GET /experiments`, `GET /experiments/{experiment_id}`, `POST /experiments`, `PATCH /experiments/{experiment_id}`, `GET /submissions`, `PATCH /submissions/{submission_id}/review`, `GET /experiments/{experiment_id}/versions`, `GET /submissions/{submission_id}/versions`, and `GET /students/{student_id}/record/pdf`.
4. **Deletions:** `DELETE /admin/labs/{lab_id}` and `DELETE /admin/batches/{batch_id}` return `409 Conflict` if referenced by any experiment (in addition to assignments/enrollments).
