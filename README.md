# College Lab Platform (`rgm_lab_platform`)

A simple web platform for college students to sign in, write Python programs in a dark-theme Monaco code editor, and run them against a FastAPI backend.

Currently includes:
- **Milestone 1:** JWT authentication (`POST /register`, `POST /login`, `GET /me`) with FastAPI, SQLite, SQLAlchemy, and bcrypt password hashing.
- **Milestone 2:** Lab page with Monaco editor (dark theme), `Run` button, and `POST /run` executing Python in a temporary folder with a 5-second timeout.

## Important Notes

- **Seed accounts are for local demo only:** the default faculty account (`FAC001` / `faculty123`) is seeded on startup; students are imported via `backend/import_students.py` from `backend/students.csv`. Do not use demo credentials in production.
- **Docker sandbox:** `POST /run` and `POST /experiments/{id}/submit` execute Python inside the local `rgm-lab-python:3.13` image (`numpy`, `pandas`, `matplotlib` headless via `Agg`, `seaborn`, `scikit-learn`, `scipy`) with no network, non-root user, read-only root/code mount, 512 MB RAM, 1 CPU, 64 PIDs limit, 15-second timeout, and at most 3 concurrent runs.
- **JWT secret:** set `JWT_SECRET_KEY` in your environment for persistent sessions across restarts. If omitted, a random secret is generated per server start.

## Build the Sandbox Docker Image (required once)

Make sure Docker Desktop is running, then build the ML Python image:
```powershell
cd d:\College_Lab_Platform
docker build -t rgm-lab-python:3.13 backend\sandbox
```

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
