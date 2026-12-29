"""Safely back up the SQLite database to a timestamped file in backups/."""

import sqlite3
from datetime import datetime
from pathlib import Path

from database import DB_PATH

BACKUPS_DIR = Path(__file__).resolve().parent.parent / "backups"


def create_backup(db_path: Path = DB_PATH, backups_dir: Path = BACKUPS_DIR) -> Path:
    """Create a consistent SQLite snapshot using the online backup API."""
    if not db_path.exists():
        raise FileNotFoundError(f"Database file not found: {db_path}")

    backups_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backups_dir / f"{db_path.stem}_{timestamp}.db"

    # SQLite's online backup API creates a safe copy even while the app is running
    with sqlite3.connect(str(db_path)) as src, sqlite3.connect(str(backup_path)) as dst:
        src.backup(dst)

    return backup_path


if __name__ == "__main__":
    dest = create_backup()
    print(f"Backup created: {dest}")
