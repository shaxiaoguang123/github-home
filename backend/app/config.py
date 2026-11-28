"""Runtime paths and limits. No secrets or credentials are embedded."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]

load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.getenv("WORKSPACE_DATA_DIR", os.getenv("DATA_DIR", str(ROOT / "data")))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "workspace.sqlite3"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")
parsed_database_url = make_url(DATABASE_URL)
if parsed_database_url.get_backend_name() == "sqlite" and parsed_database_url.database not in (
    None,
    "",
    ":memory:",
):
    DB_PATH = Path(parsed_database_url.database).resolve()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
COOKIE_NAME = "folio_session"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "336"))
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_BACKUP_BYTES = 512 * 1024 * 1024
MAX_PDF_PAGES = 200
for directory in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR):
    directory.mkdir(parents=True, exist_ok=True)
