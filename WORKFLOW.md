# College Lab Platform — Workflow Specification & Delivery Slices

## 1. Product Workflow Specification

### Authentication & Sessions
- **Invite-only activation:** No public self-signup. Only admin-listed users can activate an account using a single-use, expiring code (stored hashed) and a strong password (`10+` characters, bcrypt, not containing `reg_no`/ID, common passwords rejected).
- **Role-specific login identifiers:**
  - **Students:** `reg_no` or college email (`<reg_no>@rgmcet.edu.in`).
  - **Faculty:** registered mobile number or personal email (`FAC001` kept working until faculty contacts are loaded).
- **Session lifecycle:** Users stay signed in until explicit logout; **auto-logout when the active timetabled lab period ends applies to students only** (faculty and admin sessions are not ended at lab period boundaries). Password changes and resets revoke existing sessions immediately.

### Student Experience
- **Navigation shell:** Left sidebar (`Home`, `Labs`, `Submissions`, `Account`) and profile icon at top right.
- **Timetable gating:** Only the **currently timetabled lab** for the student's section is open (incorporating holiday/makeup/substitute overrides).
- **Experiment visibility:** Only the **current and previously unlocked experiments** are accessible.
- **Coding workspace:**
  - Python execution only (isolated Docker sandbox).
  - **Autosave** persists draft `code` and `result` continuously.
  - Student edits only `code` and `result`; `aim`, `description`, `algorithm`, and metadata are read-only.
  - **Submit only after an error-free run** (`exit_code == 0` on the current code).
  - **Approved work is locked** from edits/resubmission unless explicitly reopened by faculty.
- **Lab Record PDF:** Downloadable only **after all experiments in the lab are approved** (with valid experiment dates).

### Faculty Experience
- **Navigation shell:** Left sidebar (`Home`, `Approvals`, `Students`, `Account`) and profile icon at top right.
- **Scope:** Sees the current timetabled lab and own assigned sections (plus active substitute sessions).
- **Schedule & unlock controls:**
  - Unlocks experiments for a section, or reopens an experiment / locked approved submission.
  - Reschedules lab sessions for holidays or makeups.
- **Experiment authoring:** Creates experiments manually or from an uploaded file while writing/editing `aim`, `description`, and `algorithm` themselves.
- **Review, marks & integrity:**
  - Inspects server-executed output, approves or requests changes with comments, and **assigns marks**.
  - Sees a **similar-code warning** when student submissions closely match within an experiment.
  - Approved work is locked; **all mark changes are logged** in the audit/activity log.

### Admin Experience
- Manages **faculty**, **students**, **ML and CNS labs**, and **sections/batches**.
- Manages **assignments by file** (student rosters via CSV/XLSX; faculty allocations via CSV/XLSX/PDF).
- Manages **timetable**, **holidays**, **signup/reset codes**, and **substitute faculty**.
- Monitors section/lab **progress** and the unified **activity log**.

---

## 2. Current Implementation vs. Missing Work

| Area | Already Exists | Missing / Needs Adjustment |
|---|---|---|
| **Auth & Codes** | Disabled `/register`; hashed single-use activation & reset codes (`auth_codes`, `/admin/auth/codes`, `issue_auth_code.py`); strong password rules; `reg_no`/`@rgmcet.edu.in` + faculty email/phone/`FAC001` lookup; logout (`jti`) & password-change (`token_version`) revocation; TOTP 2FA; persistent lockouts; `security_events`; **Slice 1 Frontend Activation, Password Reset & College-Email Login UI** | Enforce strict identifier rules once faculty contacts are loaded; stay-signed-in-until-logout + **student-only auto-logout at lab period end**; Account page |
| **Labs, Timetable & Schedule** | `labs` (`CS301` ML Lab), `batches` (`CSE-III`), `faculty_assignments`, `student_enrollments`, `setup_default_batch.py` | Clear test data (keeping `admin`) and load real **ML and CNS** faculty sections; `timetable_slots`, `holidays`, `session_overrides` (faculty holiday/makeup rescheduling & **substitutes**); active-period open/closed resolver |
| **Student Workspace & PDF** | Docker ML Python sandbox + bounded fair queue (`exec_queue.py`); datasets (`/datasets`); private drafts (`GET`/`PUT /experiments/{id}/draft`); `submissions` & `submission_versions`; A4 ReportLab PDF (`record_pdf.py`); Monaco editor UI | Per-section experiment **unlock** filtering; **error-free run (`exit_code == 0`) required before submit**; **lock approved submissions**; require **all** lab experiments approved + dynamic ML/CNS title on PDF; Frontend sidebar (`Home`, `Labs`, `Submissions`, `Account`), profile icon, autosave wiring, **student-only period-end auto-logout** |
| **Faculty Controls & Grading** | Batch-scoped `/experiments` & `/submissions`; manual experiment create (with single-assignment auto-scope); date edit; approve/request changes + comments; basic 2-tab `FacultyPage.jsx` | **Unlock/reopen** endpoints & UI; **holiday/makeup rescheduling**; **experiment creation from file**; **marks** + **logged mark changes**; **similar-code warning** detector; Frontend sidebar (`Home`, `Approvals`, `Students`, `Account`) |
| **Admin Management** | `/admin/labs`, `/admin/batches`, `/admin/assignments`, `/admin/enrollments`, `/admin/roster/*` (CSV/XLSX), `/admin/allocations/pdf/*`, `/admin/auth/codes`, `/admin/security-events` | Admin faculty & individual student CRUD; CSV/XLSX faculty assignment import; timetable/holiday/substitute admin APIs; **progress** & unified **activity log** APIs; **entire Admin Frontend UI** |

---

## 3. End-to-End Delivery Slices (Build Order)

1. **Slice 1 — Activation, Password Reset & Login Screens**
   - Frontend activation (`POST /auth/activate`) and password-reset (`POST /auth/password-reset`) screens using the existing backend, live strong-password hints, college-email (`<reg_no>@rgmcet.edu.in`) & multi-ID login, server-side logout (`POST /auth/logout`), `FAC001` login preserved until faculty contacts exist, `AUTH_STRICT` kept off, and no data deleted yet.
2. **Slice 2 — Clear Test Data & Load ML and CNS Faculty Sections**
   - Back up the SQLite database (`backend/backup.py`), clear test/demo records while keeping the `admin` account, and load real **ML** and **CNS** labs, sections, student rosters, and faculty contacts/assignments.
3. **Slice 3 — Timetable & Student Screens**
   - Timetable/holidays/session-window backend + Student sidebar (`Home`, `Labs`, `Submissions`, `Account`) and top-right profile icon; open only the current timetabled lab; **auto-logout at period end for students only**; current & previous unlocked experiments only; autosave; error-free run (`exit_code == 0`) required before Submit; lock approved work; record PDF download after all lab experiments are approved (dynamic ML/CNS title).
4. **Slice 4 — Faculty Screens**
   - Faculty sidebar (`Home`, `Approvals`, `Students`, `Account`); current lab & own/substitute sections; unlock/reopen experiments; reschedule for holidays or makeups; create experiments manually or from file (writing aim, description, and algorithm themselves); check output, approve or request changes, give marks (logging mark changes); similar-code warning.
5. **Slice 5 — Admin Screens**
   - Full Admin sidebar & screens (and supporting APIs) to manage faculty, students, ML and CNS labs, sections, assignments by file, timetable, holidays, one-time signup/reset codes, substitutes, progress, and activity log (plus enabling `AUTH_STRICT` once accounts and contacts are active).
