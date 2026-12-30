# College Lab Platform — Workflow Specification & Milestone Roadmap

## 1. Product Workflow Specification

### Authentication & Sessions
- **Invite-only activation:** No public self-signup. Only admin-listed users can activate an account using a single-use, expiring code (stored hashed) and a strong password (`10+` characters, bcrypt, not containing `reg_no`/ID, common passwords rejected).
- **Role-specific login identifiers:**
  - **Students:** `reg_no` or college email (`<reg_no>@rgmcet.edu.in`).
  - **Faculty:** registered mobile number or personal email.
- **Session lifecycle:** Users stay signed in until explicit logout, with **automatic logout when the active timetabled lab period ends**. Password changes and resets revoke existing sessions immediately.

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
| **Auth & Codes** | Disabled `/register`; hashed single-use activation & reset codes (`auth_codes`, `/admin/auth/codes`, `issue_auth_code.py`); strong password rules; `reg_no`/`@rgmcet.edu.in` + faculty email/phone lookup; logout (`jti`) & password-change (`token_version`) revocation; TOTP 2FA; persistent lockouts; `security_events` | Enforce strict identifier rules per role (faculty mobile/email, student `reg_no`/college email); "stay signed in until logout" + **auto-logout at lab period end**; Frontend screens for activation, password reset, and Account |
| **Labs, Timetable & Schedule** | `labs` (`CS301` ML Lab), `batches` (`CSE-III`), `faculty_assignments`, `student_enrollments`, `setup_default_batch.py` | Seed/configure **CNS Lab** alongside ML Lab; `timetable_slots`, `holidays`, `session_overrides` (faculty holiday/makeup rescheduling & **substitutes**); active-period open/closed resolver |
| **Student Workspace & PDF** | Docker ML Python sandbox + bounded fair queue (`exec_queue.py`); datasets (`/datasets`); private drafts (`GET`/`PUT /experiments/{id}/draft`); `submissions` & `submission_versions`; A4 ReportLab PDF (`record_pdf.py`); Monaco editor UI | Per-section experiment **unlock** filtering; **error-free run (`exit_code == 0`) required before submit**; **lock approved submissions**; require **all** lab experiments approved + dynamic ML/CNS title on PDF; Frontend sidebar (`Home`, `Labs`, `Submissions`, `Account`), profile icon, autosave wiring, period-end auto-logout |
| **Faculty Controls & Grading** | Batch-scoped `/experiments` & `/submissions`; manual experiment create (with single-assignment auto-scope); date edit; approve/request changes + comments; basic 2-tab `FacultyPage.jsx` | **Unlock/reopen** endpoints & UI; **holiday/makeup rescheduling**; **experiment creation from file**; **marks** + **logged mark changes**; **similar-code warning** detector; Frontend sidebar (`Home`, `Approvals`, `Students`, `Account`) |
| **Admin Management** | `/admin/labs`, `/admin/batches`, `/admin/assignments`, `/admin/enrollments`, `/admin/roster/*` (CSV/XLSX), `/admin/allocations/pdf/*`, `/admin/auth/codes`, `/admin/security-events` | Admin faculty & individual student CRUD; CSV/XLSX faculty assignment import; timetable/holiday/substitute admin APIs; **progress** & unified **activity log** APIs; **entire Admin Frontend UI** |

---

## 3. Proposed Small Milestones

1. **Milestone W1 — Auth Rules & Period-End Session Lifecycle (Backend)**
   - *Exists:* Hashed activation/reset codes, strong password checks, multi-ID login, `jti`/`token_version` revocation, lockouts, `AUTH_STRICT`.
   - *Missing:* Restrict login identifiers by role (students: `reg_no`/college email; faculty: mobile/personal email), keep sessions active until logout, and enforce automatic expiry/logout when the active lab period ends.
2. **Milestone W2 — ML & CNS Labs, Timetable, Holidays, Rescheduling & Substitutes (Backend)**
   - *Exists:* `labs`, `batches`, `faculty_assignments`, `student_enrollments` (`CS301` ML + `CSE-III`).
   - *Missing:* Add CNS Lab; add `timetable_slots`, `holidays`, and `session_overrides` (holiday/makeup reschedules + substitute faculty); add "current open lab" endpoint returning active lab, section, and period-end timestamp.
3. **Milestone W3 — Experiment Unlock/Reopen, File Authoring, Clean-Run Submit & All-Approved PDF (Backend)**
   - *Exists:* Scoped `experiments`, `student_drafts`, Docker runner + queue, `submissions` + `submission_versions`, `record_pdf.py`.
   - *Missing:* Section experiment unlock/reopen + approved-submission lock; file-assisted experiment import (faculty writes aim/description/algorithm); require `exit_code == 0` error-free run to submit; dynamic ML/CNS lab PDF header and block download until **all** lab experiments are approved.
4. **Milestone W4 — Marks, Mark-Change Audit Log & Similar-Code Warning (Backend)**
   - *Exists:* Review status/comments, version history, `security_events`.
   - *Missing:* `marks` on submissions/versions, immutable audit log on mark changes, AST/token-normalized similar-code warning on faculty submission endpoints, and section/student progress summaries.
5. **Milestone W5 — Admin Backend Completion (Users CRUD, File Assignments & Unified Activity Log)**
   - *Exists:* Classroom CRUD, student CSV/XLSX import, allocation PDF import, code issuance, security events.
   - *Missing:* Admin create/edit/deactivate faculty & students, CSV/XLSX faculty-assignment import, and unified Admin progress & activity log APIs.
6. **Milestone W6 — Frontend Auth & Student App Redesign**
   - *Exists:* Login card (`App.jsx`), experiment list (`StudentPage.jsx`), Monaco Python editor + Run/Submit + toast + PDF download (`LabPage.jsx`).
   - *Missing:* Activation & reset screens; left sidebar (`Home`, `Labs`, `Submissions`, `Account`) + top-right profile menu; timetable open-lab gate & period-end auto-logout; `GET`/`PUT /draft` autosave; clean-run-before-submit UI gate; locked approved view; all-approved record status.
7. **Milestone W7 — Frontend Faculty App Redesign**
   - *Exists:* 2-tab `FacultyPage.jsx` (manual create, date edit, output view, approve/request changes).
   - *Missing:* Left sidebar (`Home`, `Approvals`, `Students`, `Account`); current lab & own/substitute sections view; unlock/reopen controls; holiday/makeup reschedule UI; file-assisted experiment creation; marks & mark-change flow; similar-code warning badge/diff.
8. **Milestone W8 — Frontend Admin App**
   - *Exists:* Backend `/admin/*` APIs only (no Admin UI in `frontend/`).
   - *Missing:* Admin sidebar & pages for faculty, students, ML & CNS labs, sections, file imports, timetable, holidays, signup/reset codes, substitutes, progress, and activity log.
