# Agent Rules

- Inspect only the relevant files first.
- Frontend edits in `frontend/` are allowed when needed for the requested task.
- Do only the requested task; do not add unrequested features or refactors.
- Back up the SQLite database (`backend/backup.py`) before any schema changes.
- Docs-only changes: no tests. Small changes: related tests only. Database, auth or runner changes, and before any push: full suite.
- Commit locally only; never push unless explicitly asked.
- Reply with only a short summary, what passed, and how to run.
