"""Every test gets an isolated real SQLite database, never application user data."""

import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

TEST_ROOT = Path(tempfile.mkdtemp(prefix="folio-pytest-"))
os.environ["WORKSPACE_DATA_DIR"] = str(TEST_ROOT)
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_ROOT / 'workspace.sqlite3'}"
os.environ["WORKSPACE_TESTING"] = "1"
os.environ["OCR_WORKER_ENABLED"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.backup import SCHEMA_VERSION
from app.bootstrap import seed_defaults
from app.config import BACKUP_DIR, UPLOAD_DIR
from app.content import setup_fts
from app.db import Base, SessionLocal, engine
from app.main import app


@pytest.fixture(autouse=True)
def isolated_database():
    engine.dispose()
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS content_fts"))
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        conn.execute(text("DROP INDEX IF EXISTS one_active_study"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        setup_fts(conn)
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:head)"), {"head": SCHEMA_VERSION})
        conn.execute(
            text(
                "CREATE UNIQUE INDEX one_active_study ON study_sessions((1)) WHERE status IN ('running','paused')"
            )
        )
    for directory in (UPLOAD_DIR, BACKUP_DIR):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir(parents=True)
    with SessionLocal() as db:
        seed_defaults(db)
    yield
    engine.dispose()


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


@pytest.fixture
def admin_client(client):
    response = client.post(
        "/api/auth/setup", json={"username": "testadmin", "password": "TestOnly-" + secrets.token_urlsafe(24)}
    )
    assert response.status_code == 201, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session
