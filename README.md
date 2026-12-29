# College Lab Platform (`rgm_lab_platform`)

A simple web platform for college students to sign in, write Python programs in a dark-theme Monaco code editor, and run them against a FastAPI backend.

Currently includes:
- **Milestone 1:** JWT authentication (`POST /register`, `POST /login`, `GET /me`) with FastAPI, SQLite, SQLAlchemy, and bcrypt password hashing.
- **Milestone 2:** Lab page with Monaco editor (dark theme), `Run` button, and `POST /run` executing Python in a temporary folder with a 5-second timeout.

## Important Notes

- **Seed accounts are for local demo only:** default accounts are seeded automatically on startup for testing (`FAC001` / `faculty123` for faculty, and `STU001` or `STU002` / `student123` for students). Do not use these credentials in production.
- **Code execution is not sandboxed yet:** `POST /run` executes submitted Python code directly in a subprocess with only a 5-second timeout and temporary directory cleanup. Do not expose this app to untrusted users or the public internet until proper sandboxing/isolation is added.
- **JWT secret:** set `JWT_SECRET_KEY` in your environment for persistent sessions across restarts. If omitted, a random secret is generated per server start.

## Run Locally (PowerShell)

Open two PowerShell terminals.

**Terminal 1 — Backend (`http://localhost:8000`):**
```powershell
cd d:\College_Lab_Platform\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

**Terminal 2 — Frontend (`http://localhost:5173`):**
```powershell
cd d:\College_Lab_Platform\frontend
npm run dev
```

Optional — set a persistent JWT secret before starting the backend:
```powershell
$env:JWT_SECRET_KEY = "replace-with-a-strong-random-secret"
```

## Backup and Restore (SQLite)

Create a safe, timestamped snapshot in `backups/` (works even while the backend is running):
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
