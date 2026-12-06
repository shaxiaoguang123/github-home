"""Versioned SQLite+attachment snapshots and validated recoverable restoration."""

import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path, PurePosixPath

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from filelock import FileLock, Timeout
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import audit
from .config import BACKUP_DIR, DATA_DIR, DB_PATH, MAX_BACKUP_BYTES, ROOT, UPLOAD_DIR
from .db import SessionLocal, engine, get_db

router = APIRouter(prefix="/api/backup", tags=["backup"], dependencies=[Depends(require_admin)])
FORMAT_VERSION = 2
SCHEMA_VERSION = ScriptDirectory.from_config(Config(str(ROOT / "backend/alembic.ini"))).get_current_head()
V1_TABLES = frozenset(
    [
        "admin_users",
        "attachment_references",
        "attachments",
        "audit_logs",
        "auth_sessions",
        "categories",
        "content_revisions",
        "contents",
        "daily_reflections",
        "import_jobs",
        "learning_events",
        "login_attempts",
        "personal_states",
        "plans",
        "practice_answers",
        "practice_sessions",
        "review_cards",
        "review_logs",
        "site_settings",
        "study_sessions",
        "tags",
        "tasks",
    ]
)
JOURNAL = DATA_DIR / "restore-journal.json"


def digest_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def recover_interrupted_restore():
    if not JOURNAL.exists():
        return
    try:
        info = json.loads(JOURNAL.read_text())
        stage_path = Path(info["stage"])
        token_match = re.fullmatch(r"\.restore-([a-f0-9]{32})", stage_path.name)
        if not token_match or info.get("phase") not in ("prepared", "committed"):
            raise ValueError("invalid restore token or phase")
        token = token_match.group(1)
        expected = {
            "stage": DATA_DIR / f".restore-{token}",
            "old_db": DATA_DIR / f".old-database-{token}",
            "old_uploads": DATA_DIR / f".old-uploads-{token}",
        }
        for key, correct in expected.items():
            candidate = Path(info[key])
            if candidate != correct or candidate.resolve() != correct or candidate.is_symlink():
                raise ValueError("invalid restore path")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("Unsafe restore journal") from exc
    old_db = Path(info["old_db"])
    old_uploads = Path(info["old_uploads"])
    stage = Path(info["stage"])
    if info.get("phase") != "committed":
        if old_db.exists():
            # The replacement database may have produced WAL before interruption.
            for suffix in ("-wal", "-shm"):
                Path(str(DB_PATH) + suffix).unlink(missing_ok=True)
            DB_PATH.unlink(missing_ok=True)
            os.replace(old_db, DB_PATH)
        if old_uploads.exists():
            if UPLOAD_DIR.exists():
                shutil.rmtree(UPLOAD_DIR)
            os.replace(old_uploads, UPLOAD_DIR)
    else:
        old_db.unlink(missing_ok=True)
        if old_uploads.exists():
            shutil.rmtree(old_uploads)
    if stage.exists():
        shutil.rmtree(stage)
    JOURNAL.unlink(missing_ok=True)


def snapshot_before_upgrade(db_path, backup_dir, target_revision):
    """Preserve the WAL-consistent SQLite file before Alembic can change it."""
    if not db_path.is_file():
        return None
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as source:
        if not source.execute("SELECT 1 FROM sqlite_master WHERE name='alembic_version'").fetchone():
            return None
        previous = source.execute("SELECT version_num FROM alembic_version").fetchone()
        if previous is None or previous[0] == target_revision:
            return None
        stage = tempfile.NamedTemporaryFile(dir=backup_dir, prefix=".pre-upgrade-", delete=False)
        stage.close()
        path = Path(stage.name)
        try:
            with closing(sqlite3.connect(path)) as target:
                source.backup(target)
                if target.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("升级前数据库快照未通过完整性检查")
            destination = (
                backup_dir / f"pre-upgrade-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}.sqlite3"
            )
            os.replace(path, destination)
            return destination
        finally:
            path.unlink(missing_ok=True)


def create_backup():
    if engine.dialect.name != "sqlite":
        raise HTTPException(501, "此备份格式仅支持SQLite部署")
    filename = f"folio-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}.zip"
    destination = BACKUP_DIR / filename
    with tempfile.TemporaryDirectory(prefix="folio-backup-") as temp:
        snapshot = Path(temp) / "database.sqlite3"
        source = sqlite3.connect(DB_PATH)
        target = sqlite3.connect(snapshot)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        members = [("database.sqlite3", snapshot)]
        if UPLOAD_DIR.exists():
            members.extend(
                (f"uploads/{p.relative_to(UPLOAD_DIR).as_posix()}", p)
                for p in sorted(UPLOAD_DIR.rglob("*"))
                if p.is_file() and not p.is_symlink()
            )
        total = sum(path.stat().st_size for _, path in members)
        if total > MAX_BACKUP_BYTES:
            raise HTTPException(413, "备份超过512MB限制，请先清理或离线归档")
        manifest = {
            "format": "folio-workspace",
            "version": FORMAT_VERSION,
            "schema_version": SCHEMA_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
            "files": [
                {"path": name, "size": path.stat().st_size, "sha256": digest_file(path)}
                for name, path in members
            ],
        }
        try:
            with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as z:
                for name, path in members:
                    z.write(path, name)
                z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        except Exception:
            destination.unlink(missing_ok=True)
            raise
    return {
        "filename": filename,
        "size": destination.stat().st_size,
        "created_at": manifest["created_at"],
        "url": f"/api/backup/{filename}",
    }


def safe_member(name):
    path = PurePosixPath(name)
    return (
        path.as_posix() == name
        and all(part not in ("", ".", "..") for part in name.split("/"))
        and not path.is_absolute()
        and "\\" not in name
        and ".." not in path.parts
        and ":" not in name
        and "\x00" not in name
        and (name in ("manifest.json", "database.sqlite3") or name.startswith("uploads/"))
    )


def table_signature(connection, table):
    columns = sorted(tuple(row[1:]) for row in connection.execute(f'PRAGMA table_xinfo("{table}")'))
    keys = sorted(tuple(row[2:]) for row in connection.execute(f'PRAGMA foreign_key_list("{table}")'))
    indexes = []
    for row in connection.execute(f'PRAGMA index_list("{table}")'):
        index_name = row[1].replace('"', '""')
        fields = tuple(info[2] for info in connection.execute(f'PRAGMA index_info("{index_name}")'))
        index_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (row[1],)
        ).fetchone()
        expression = re.sub(r"\s+", "", (index_sql[0] or "").lower()) if index_sql and row[4] else ""
        indexes.append((row[2], fields, row[4], expression))
    sql = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()[0]
    checks = sorted(
        re.sub(r"\s+", "", item.lower()) for item in re.findall(r"CHECK\s*\(([^)]*)\)", sql, re.I)
    )
    return columns, keys, sorted(indexes, key=repr), checks


@lru_cache(maxsize=7)
def trusted_schema(revision):
    # Compare each supported backup to the original migration, before opening it for migration.
    with tempfile.TemporaryDirectory(prefix="margin-schema-") as tmp:
        path = Path(tmp) / "trusted.sqlite3"
        migrate_copy(path, revision)
        with closing(sqlite3.connect(path)) as conn:
            names = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'"
                )
            }
            tables = {name: table_signature(conn, name) for name in names}
            virtual_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='content_fts'").fetchone()[0]
            return tables, virtual_sql


def migrate_copy(path, revision):
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "backend/alembic.ini"), "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "WORKSPACE_DATA_DIR": str(path.parent), "DATABASE_URL": f"sqlite:///{path}"},
        capture_output=True,
        check=True,
    )


def validate_database_schema(conn, revision=SCHEMA_VERSION):
    tables, fts = trusted_schema(revision)
    names = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'"
        )
    }
    if names != tables.keys():
        raise ValueError("数据库表结构不符")
    if conn.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
        raise ValueError("数据库包含不允许的触发器或视图")
    for name, expected in tables.items():
        if table_signature(conn, name) != expected:
            raise ValueError(f"数据库约束或索引版本不匹配：{name}")
    actual = conn.execute("SELECT sql FROM sqlite_master WHERE name='content_fts'").fetchone()[0]
    if re.sub(r"\s+", "", actual.lower()) != re.sub(r"\s+", "", fts.lower()):
        raise ValueError("全文索引结构不兼容")


def validate_source_snapshots(conn, archive, manifest):
    """Resolve document versions, preview hashes and source-answer block references."""
    required = {}
    docs = {}
    for jid, options, aid, digest in conn.execute(
        "SELECT j.id,j.options,a.id,a.sha256 FROM import_jobs j JOIN attachments a ON a.id=j.attachment_id"
    ):
        docs[jid] = (aid, digest)
        version = json.loads(options or "{}").get("document_version")
        if version:
            required[(jid, version)] = set()
    # The first two V2 schemas predate import reviews. Their schema has already been verified.
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='import_reviews'").fetchone():
        for jid, version, drafts, unassigned, ignored in conn.execute(
            "SELECT import_id,document_version,drafts,unassigned,ignored FROM import_reviews"
        ):
            owned = list(json.loads(unassigned)) + [b["id"] for b in json.loads(ignored)]
            for draft in json.loads(drafts):
                owned.extend(draft["question_block_ids"])
                owned.extend(draft["answer_block_ids"])
            if len(owned) != len(set(owned)):
                raise ValueError("复核快照中的原文块重复归属")
            required.setdefault((jid, version), set()).update(owned)
    for (value,) in conn.execute(
        "SELECT provenance FROM answer_revisions r JOIN answer_entries a ON a.id=r.answer_entry_id "
        "WHERE a.origin_kind='document' AND a.answer_type='source'"
    ):
        provenance = json.loads(value)
        ids = required.setdefault((provenance["document_id"], provenance["document_version"]), set())
        ids.update(provenance["question_block_ids"])
        ids.update(provenance["block_ids"])
    if (
        manifest
        and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='question_document_sources'"
        ).fetchone()
    ):
        columns = {row[1] for row in conn.execute("PRAGMA table_info(question_document_sources)")}
        citation_field = "citations" if "citations" in columns else "'[]'"
        for jid, version, question, answer, citations in conn.execute(
            f"SELECT import_id,document_version,question_block_ids,answer_block_ids,{citation_field}"
            " FROM question_document_sources"
        ):
            ids = required.setdefault((jid, version), set())
            ids.update(json.loads(question))
            ids.update(json.loads(answer))
            for note in json.loads(citations):
                ids.update(note["block_ids"])
    for (jid, version), ids in required.items():
        if not re.fullmatch(r"[a-f0-9]{32}", version):
            raise ValueError("文档版本无效")
        prefix = f"uploads/import-{jid}/"
        data = json.loads(archive.read(prefix + version + ".json"))
        if (
            data["document_version"] != version
            or data["document_id"] != jid
            or (data["attachment_id"], data["file_sha256"]) != docs[jid]
            or not ids.issubset({block["id"] for block in data["blocks"]})
        ):
            raise ValueError("文档来源引用不完整")
        for page in data["pages"]:
            image = page["preview_sha256"]
            if image is not None and manifest[prefix + image + ".png"]["sha256"] != image:
                raise ValueError("预览图版本不匹配")
            expected_url = f"/api/import/{jid}/ir/{version}/pages/{page['page']}" if image else None
            if page.get("preview_url") != expected_url:
                raise ValueError("预览地址无效")


def validate_research_snapshots(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_runs'").fetchone():
        return
    for rid, selected_json, report_json, job_id in conn.execute(
        "SELECT id,selected,report,job_id FROM research_runs"
    ):
        selected = json.loads(selected_json)
        report = json.loads(report_json)
        sources = {}
        for sid, body, digest in conn.execute(
            "SELECT id,body,digest FROM research_sources WHERE run_id=?", (rid,)
        ):
            if hashlib.sha256(body.encode("utf-8")).hexdigest() != digest:
                raise ValueError("研究来源快照的哈希不一致")
            sources[sid] = (body, digest)
        if (
            not isinstance(selected, list)
            or not set(selected) <= sources.keys()
            or len(selected) != len(set(selected))
        ):
            raise ValueError("研究授权来源不完整")
        if job_id:
            kind, payload = conn.execute("SELECT kind,payload FROM ai_jobs WHERE id=?", (job_id,)).fetchone()
            if kind != "research" or json.loads(payload)["run_id"] != rid:
                raise ValueError("研究任务归属不一致")
        if not isinstance(report, dict):
            raise ValueError("研究报告格式无效")
        seen = set()
        for f in report.get("findings", []):
            sid = f["source_id"]
            if sid not in selected or f["id"] in seen:
                raise ValueError("研究报告引用了未选来源或重复发现")
            body, digest = sources[sid]
            a, b = f["start"], f["end"]
            if (
                type(a) is not int
                or type(b) is not int
                or not 0 <= a < b <= len(body)
                or f["digest"] != digest
                or body[a:b] != f["quote"]
            ):
                raise ValueError("研究引句无法定位到快照")
            seen.add(f["id"])
        if any(not set(section["finding_ids"]) <= seen for section in report.get("sections", [])):
            raise ValueError("研究结论缺少来源引用")


def validate_backup(raw):
    if len(raw) > MAX_BACKUP_BYTES:
        raise HTTPException(413, "备份文件过大")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        infos = archive.infolist()
        if len(infos) > 20000:
            raise ValueError("文件数量超过限制")
        names = [i.filename for i in infos]
        if len(names) != len(set(names)):
            raise ValueError("重复文件路径")
        total = 0
        for info in infos:
            mode = (info.external_attr >> 16) & 0o170000
            if not safe_member(info.filename) or info.is_dir() or mode == stat.S_IFLNK or info.flag_bits & 1:
                raise ValueError("不安全的归档路径或文件类型")
            total += info.file_size
            if total > MAX_BACKUP_BYTES:
                raise ValueError("解压大小超过512MB限制")
            if (
                info.file_size > 10_000_000
                and info.compress_size
                and info.file_size / info.compress_size > 1000
            ):
                raise ValueError("异常压缩比")
        if "manifest.json" not in names or "database.sqlite3" not in names:
            raise ValueError("缺少备份清单或数据库")
        if archive.getinfo("manifest.json").file_size > 5_000_000:
            raise ValueError("备份清单过大")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != "folio-workspace" or (
            manifest.get("version"),
            manifest.get("schema_version"),
        ) not in (
            (1, "0001_initial"),
            (2, "0002_answers"),
            (2, "0003_ai"),
            (2, "0004_projects"),
            (2, "0005_integrity"),
            (2, "0006_research"),
            (2, "0007_question_sources"),
            (2, "0008_answers"),
            (2, "0009_notebooks"),
            (2, "0010_presets"),
            (2, "0011_task_preset"),
            (2, "0012_blog"),
            (2, "0013_folder_trash"),
            (2, "0014_category_aliases"),
            (2, "0015_dispatch"),
            (2, "0016_scopes"),
            (2, "0017_format"),
            (2, "0018_upload"),
            (FORMAT_VERSION, SCHEMA_VERSION),
        ):
            raise ValueError("不兼容的备份版本")
        declared = manifest.get("files")
        if not isinstance(declared, list):
            raise ValueError("备份清单无效")
        expected = {x["path"]: x for x in declared}
        if len(expected) != len(declared) or set(expected) != set(names) - {"manifest.json"}:
            raise ValueError("清单和实际文件不一致")
        for name, item in expected.items():
            if archive.getinfo(name).file_size != item["size"]:
                raise ValueError("文件大小不匹配")
            h = hashlib.sha256()
            size = 0
            with archive.open(name) as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    size += len(chunk)
                    if size > item["size"]:
                        raise ValueError("文件超出声明大小")
                    h.update(chunk)
            if h.hexdigest() != item["sha256"]:
                raise ValueError("文件完整性校验失败")
        with tempfile.TemporaryDirectory(prefix="folio-validate-") as temp:
            path = Path(temp) / "database.sqlite3"
            path.write_bytes(archive.read("database.sqlite3"))
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                validate_database_schema(conn, manifest["schema_version"])
                # Structural validation happens before evaluating CHECK expressions.
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("数据库完整性检查失败")
                if conn.execute("PRAGMA foreign_key_check").fetchall():
                    raise ValueError("数据库包含无效关联")
                version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
                if not version or version[0] != manifest["schema_version"]:
                    raise ValueError("数据库迁移版本不兼容")
                if manifest["version"] == FORMAT_VERSION:
                    validate_source_snapshots(conn, archive, expected)
                    validate_research_snapshots(conn)
                for storage_key, size, digest in conn.execute(
                    "SELECT storage_key,size,sha256 FROM attachments"
                ):
                    key = f"uploads/{storage_key}"
                    if (
                        not safe_member(key)
                        or key not in expected
                        or expected[key]["size"] != size
                        or expected[key]["sha256"] != digest
                    ):
                        raise ValueError("数据库附件与清单不一致")
            finally:
                conn.close()
        archive.close()
        return manifest
    except HTTPException:
        raise
    except (
        KeyError,
        TypeError,
        ValueError,
        sqlite3.Error,
        zipfile.BadZipFile,
        RuntimeError,
        json.JSONDecodeError,
    ) as exc:
        raise HTTPException(422, f"备份验证失败：{str(exc)[:180]}") from exc


@contextmanager
def stopped_workers(restart):
    from . import ai, ocr_worker, project_scheduler

    ai.stop_worker()
    project_scheduler.stop_worker()
    ocr_worker.stop_worker()
    try:
        with ExitStack() as locks:
            try:
                # Standalone workers may have been started by another process.
                for name in (
                    ".workspace-cli-write.lock",
                    ".ai-worker.lock",
                    ".ocr-worker.lock",
                    ".version-check.lock",
                ):
                    locks.enter_context(FileLock(DATA_DIR / name, timeout=0))
            except Timeout:
                raise HTTPException(409, "仍有独立后台任务运行，请等待其结束再恢复") from None
            yield
    finally:
        if restart:
            ocr_worker.start_worker()
            ai.start_worker()
            project_scheduler.start_worker()


def restore_backup(raw, *, restart_workers=True):
    return _restore_validated(raw, validate_backup(raw), restart_workers=restart_workers)


def _restore_validated(raw, manifest, *, restart_workers):
    token = uuid.uuid4().hex
    stage = DATA_DIR / f".restore-{token}"
    stage.mkdir()
    staged_uploads = stage / "uploads"
    staged_uploads.mkdir()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for member in manifest["files"]:
            name = member["path"]
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, target.open("wb") as dest:
                shutil.copyfileobj(source, dest, 1024 * 1024)
    if manifest["schema_version"] != SCHEMA_VERSION:
        # Migrate only the isolated copy; the live database remains in place until validation succeeds.
        try:
            target = stage / "database.sqlite3"
            migrate_copy(target, SCHEMA_VERSION)
            # Release the staged WAL handle before moving the database to its live filename.
            with closing(sqlite3.connect(target)) as migrated:
                validate_database_schema(migrated)
                if (
                    migrated.execute("PRAGMA foreign_key_check").fetchall()
                    or migrated.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                ):
                    raise ValueError("升级后数据库完整性检查失败")
                migrated.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception as exc:
            shutil.rmtree(stage)
            raise HTTPException(422, "旧备份升级或完整性验证失败") from exc
    old_db = DATA_DIR / f".old-database-{token}"
    old_uploads = DATA_DIR / f".old-uploads-{token}"
    journal = {
        "old_db": str(old_db),
        "old_uploads": str(old_uploads),
        "stage": str(stage),
        "phase": "prepared",
    }
    from .ai_models import AIJob

    try:
        with stopped_workers(restart_workers):
            return _replace_staged(stage, staged_uploads, old_db, old_uploads, journal, AIJob)
    finally:
        if stage.exists() and not JOURNAL.exists():
            shutil.rmtree(stage)


def _replace_staged(stage, staged_uploads, old_db, old_uploads, journal, AIJob):
    # The pre-restore snapshot covers even the last worker commit before its exit.
    previous = create_backup()
    engine.dispose()
    try:
        # The ASGI restore barrier has drained ordinary requests, including downloads.
        # SQLite backup already includes WAL; checkpoint before replacing the old DB.
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        atomic_json(JOURNAL, journal)
        for suffix in ("-wal", "-shm"):
            Path(str(DB_PATH) + suffix).unlink(missing_ok=True)
        os.replace(DB_PATH, old_db)
        os.replace(UPLOAD_DIR, old_uploads)
        os.replace(stage / "database.sqlite3", DB_PATH)
        os.replace(staged_uploads, UPLOAD_DIR)
        with SessionLocal() as db:
            from .ai_models import Dispatch
            from .models import AuthSession, ImportJob

            db.execute(delete(AuthSession))
            for job in db.query(AIJob).filter(AIJob.status.in_(("queued", "running"))):
                job.status = "interrupted"
                # An older snapshot cannot tell whether requests were sent after backup.
                # Local replay is safe only for persisted responses or a join with no transport.
                dispatch = db.query(Dispatch).filter_by(job_id=job.id, attempt=job.attempt).first()
                if (
                    job.kind not in ("probe", "research")
                    and not job.payload.get("joining")
                    and not (dispatch and dispatch.state == "saved")
                ):
                    job.error_code = "result_unknown"
                    if dispatch and dispatch.state == "sent":
                        dispatch.state = "unknown"
                    job.attempt += 1
                if job.kind == "research":
                    from .research import job_event

                    job_event(db, job, "run.interrupted", reason="backup_restored")
            for job in db.query(ImportJob).filter(ImportJob.status == "processing"):
                job.status = "queued"
                job.progress = 0
                job.error = ""
            audit(db, "backup.restore", "system", details={"previous_backup": previous["filename"]})
            db.commit()
        journal["phase"] = "committed"
        atomic_json(JOURNAL, journal)
        recover_interrupted_restore()
    except Exception:
        engine.dispose()
        recover_interrupted_restore()
        raise
    return {
        "ok": True,
        "previous_backup": previous["filename"],
        "message": "恢复成功。原会话已失效，请重新登录。",
    }


async def read_backup_upload(file):
    chunks = []
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > MAX_BACKUP_BYTES:
            raise HTTPException(413, "备份超过512MB")
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("")
def list_backups():
    rows = []
    for path in sorted(BACKUP_DIR.glob("folio-*.zip"), reverse=True):
        rows.append(
            {
                "filename": path.name,
                "size": path.stat().st_size,
                "created_at": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
                "url": f"/api/backup/{path.name}",
            }
        )
    return {"items": rows, "total": len(rows)}


@router.post("", status_code=201)
def backup(db: Session = Depends(get_db)):
    db.commit()
    result = create_backup()
    audit(db, "backup.create", "backup", result["filename"])
    db.commit()
    return result


@router.post("/validate")
async def validate(file: UploadFile = File(...)):
    manifest = validate_backup(await read_backup_upload(file))
    return {"valid": True, "manifest": manifest}


@router.post("/restore")
async def restore(
    request: Request, file: UploadFile = File(...), confirm: str = Form(...), db: Session = Depends(get_db)
):
    if confirm != "RESTORE":
        raise HTTPException(409, "请输入RESTORE确认恢复")
    raw = await read_backup_upload(file)
    db.close()
    # Processing happens in a worker thread without blocking the event loop.
    from starlette.concurrency import run_in_threadpool

    # Hashing and old-schema validation use an isolated DB, so readers can keep using the workspace.
    manifest = await run_in_threadpool(validate_backup, raw)
    async with request.app.state.request_barrier.drain_readers():
        return await run_in_threadpool(_restore_validated, raw, manifest, restart_workers=True)


@router.get("/{filename}")
def download_backup(filename: str):
    if not re.fullmatch(r"folio-\d{8}T\d{6}-[a-f0-9]{8}\.zip", filename):
        raise HTTPException(404, "备份不存在")
    path = BACKUP_DIR / filename
    if not path.is_file():
        raise HTTPException(404, "备份不存在")
    return FileResponse(
        path, media_type="application/zip", filename=filename, headers={"Cache-Control": "no-store"}
    )
