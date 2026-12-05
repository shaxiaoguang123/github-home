"""Check a local upgrade on a disposable SQLite backup. Only print aggregate results."""

import argparse
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def check(db):
    if (
        db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("Database integrity or reference check failed")


def rehearse(data):
    uploads = (data / "uploads").resolve()
    with tempfile.TemporaryDirectory(prefix="margin-rehearsal-") as tmp:
        path = Path(tmp) / "trial.sqlite3"
        original = Path(tmp) / "original.sqlite3"
        uri = (data / "workspace.sqlite3").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as source, closing(sqlite3.connect(original)) as backup:
            source.backup(backup)
            check(backup)
            with closing(sqlite3.connect(path)) as trial:
                backup.backup(trial)
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
            cwd=ROOT,
            check=True,
            env={**os.environ, "WORKSPACE_DATA_DIR": tmp, "DATABASE_URL": f"sqlite:///{path}"},
        )
        with closing(sqlite3.connect(path)) as db:
            check(db)
            db.execute("ATTACH DATABASE ? AS old", (str(original),))
            tables = db.execute("""SELECT name FROM old.sqlite_master WHERE type='table'
                AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'""").fetchall()
            for (name,) in tables:
                table = quote(name)
                cols = ",".join(quote(row[1]) for row in db.execute(f"PRAGMA old.table_info({table})"))
                # Compare multiplicities too, including duplicate rows and NULLs.
                projections = [
                    f"SELECT {cols},count(*) FROM {schema}.{table} GROUP BY {cols}"
                    for schema in ("old", "main")
                ]
                for a, b in (projections, reversed(projections)):
                    if db.execute(f"{a} EXCEPT {b} LIMIT 1").fetchone():
                        raise ValueError(f"Original columns changed in {name}")
            missing = db.execute("""SELECT count(*) FROM contents c LEFT JOIN note_locations n
                ON n.content_id=c.id WHERE c.kind IN ('note','algorithm','interview') AND n.folder_id IS NULL""").fetchone()[
                0
            ]
            if missing:
                raise ValueError("Some migrated notes have no folder")
            count = 0
            for key, size, digest in db.execute("SELECT storage_key,size,sha256 FROM attachments"):
                file = (uploads / key).resolve()
                if not file.is_relative_to(uploads) or not file.is_file() or file.stat().st_size != size:
                    raise ValueError("Missing, misplaced or truncated attachment")
                with file.open("rb") as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                        raise ValueError("Attachment checksum mismatch")
                count += 1
            old, new = (
                db.execute(f"SELECT version_num FROM {schema}.alembic_version").fetchone()[0]
                for schema in ("old", "main")
            )
            print(f"{old} -> {new}: {len(tables)} unchanged tables, {count} verified attachments")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "data", type=Path, help="Trusted local Margin data directory with workspace.sqlite3 and uploads"
    )
    rehearse(parser.parse_args().data)
