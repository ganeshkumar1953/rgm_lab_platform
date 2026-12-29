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
- `422 Unprocessable Content` — request body validation error

---

## Authentication

### `POST /login`
- **Role:** Public (no token required)
- **Notes:** After 5 consecutive wrong passwords for the same `reg_no`, login for that `reg_no` is locked for 5 minutes and returns `429 Too Many Requests`. A successful login resets the failure counter.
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
    "token_type": "bearer"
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
- **Role:** Any authenticated user (`student` or `faculty`)
- **Notes:** Executes Python code in an isolated Docker container (no network, 256 MB memory, 1 CPU, 64 PIDs, 5 s timeout, non-root, read-only root/code mount). Max 3 concurrent runs.
- **Request:**
  ```json
  {
    "language": "python",
    "code": "print('hello')"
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
  - On timeout: `exit_code` is `124` and `stderr` includes `Execution timed out after 5 seconds.`
  - If Docker is unavailable: `exit_code` is `127` (never falls back to host execution).

---

## Experiments

### `GET /experiments`
- **Role:** Any authenticated user (`student` or `faculty`)
- **Notes:** Students receive only their own submission status/comment/date (`submission_count` is `null`). Faculty receive `submission_count` (student-specific fields are `null`).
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
- **Role:** Any authenticated user (`student` or `faculty`)
- **Notes:** Students receive only their own `my_submission` (or `null`). Faculty always receive `my_submission: null`.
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
- **Errors:** `404 Not Found` if experiment does not exist.

### `POST /experiments`
- **Role:** `faculty` only
- **Request:**
  ```json
  {
    "number": 3,
    "title": "Decision Tree Basics",
    "aim": "...",
    "description": "...",
    "algorithm": "...",
    "experiment_date": "2026-07-16"
  }
  ```
- **Response (`201 Created`):** `ExperimentDetailOut` object (`my_submission: null`).
- **Errors:** `400 Bad Request` if `number` already exists; `403 Forbidden` for students.

### `PATCH /experiments/{experiment_id}`
- **Role:** `faculty` only
- **Request:**
  ```json
  {
    "experiment_date": "2026-07-20"
  }
  ```
- **Response (`200 OK`):** Updated `ExperimentDetailOut` object (`my_submission: null`).
- **Errors:** `404 Not Found` if experiment does not exist; `403 Forbidden` for students.

---

## Submissions

### `POST /experiments/{experiment_id}/submit`
- **Role:** `student` only
- **Notes:** Runs `code` on the server (via Docker sandbox), stores server-captured `output`/`stderr`/`exit_code`, `result`, and timestamp. Resubmitting updates the student's existing row and resets `status` to `"submitted"`, clearing `faculty_comment` and `reviewed_at`.
- **Request:**
  ```json
  {
    "code": "print('hello')",
    "result": "Program printed hello successfully."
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
- **Errors:** `404 Not Found` if experiment does not exist; `403 Forbidden` for faculty.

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
