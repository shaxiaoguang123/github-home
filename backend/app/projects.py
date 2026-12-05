"""Private, versioned project dossiers. Only indexed excerpts can become evidence."""

import hashlib
import io
import json
import os
import re
import stat
import threading
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import Field
from sqlalchemy import func, insert, literal, select
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import serialize
from .db import SessionLocal, get_db
from .models import Content, PersonalState, PracticeSession
from .schemas import StrictModel as BaseModel
from .v2_models import Evidence, ProjectLink, ProjectProfile, ProjectSnapshot

router = APIRouter(prefix="/api/v2/projects", dependencies=[Depends(require_admin)])
SUFFIXES = set(".py .c .cc .cpp .h .hpp .rs .go .js .ts .tsx .java .swift .sql .md .txt .cs .kt .vue".split())
IGNORE = {"node_modules", "vendor", "dist", "build", "target", "coverage", "venv", "__pycache__", "fixtures"}
SENSITIVE = re.compile(r"secret|credential|passw(or)?d|private.key|api[_-]?key|access[_-]?token", re.I)
KEY_VALUE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:sk-|ghp_|github_pat_|AKIA)[A-Za-z0-9_-]{12,}|(?:password|secret|token|api[_-]?key)\s*[:=]\s*[\"'][^\"']{8,}",
    re.I,
)
LIMIT = 8 * 1024 * 1024


def checked_content(db, cid, kind):
    row = db.get(Content, cid)
    if not row or row.kind != kind or row.deleted_at:
        raise HTTPException(404, "内容不存在")
    return row


def evidence_query(pid, active=True):
    stmt = select(Evidence).join(ProjectSnapshot).where(ProjectSnapshot.project_id == pid)
    return stmt.where(ProjectSnapshot.active.is_(True)) if active else stmt


def project_index_text(db, pid):
    # Raw source stays private, including for public project showcase entries.
    profile = db.get(ProjectProfile, pid)
    texts = [profile.dossier, profile.contribution] if profile else []
    texts.extend(row[0] for row in db.execute(evidence_query(pid).with_only_columns(Evidence.body)))
    return "\n".join(texts)


class ProfileIn(BaseModel):
    dossier: str = Field("", max_length=30000)
    contribution: str = Field("", max_length=12000)
    github_repo: str = Field("", max_length=180, pattern=r"^(?:[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+)?$")
    check_interval: Literal["off", "startup", "daily", "weekly"] = "off"


@router.get("/{pid}")
def profile(pid: int, db: Session = Depends(get_db)):
    checked_content(db, pid, "project")
    row = db.get(ProjectProfile, pid)
    snapshots = db.scalars(
        select(ProjectSnapshot)
        .where(ProjectSnapshot.project_id == pid)
        .order_by(ProjectSnapshot.id.desc())
        .limit(200)
    )
    return {
        "profile": serialize(row) if row else ProfileIn().model_dump(),
        "snapshots": [serialize(x) for x in snapshots],
    }


@router.put("/{pid}")
def set_profile(pid: int, data: ProfileIn, db: Session = Depends(get_db)):
    from .content import index_content

    project = checked_content(db, pid, "project")
    p = db.get(ProjectProfile, pid) or ProjectProfile(project_id=pid)
    if p.github_repo != data.github_repo:
        p.checked_at = ""
        p.check_result = ""
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    db.add(p)
    db.flush()
    index_content(db, project)
    db.commit()
    return serialize(p)


def source_files(name, raw):
    if not raw or len(raw) > LIMIT:
        raise ValueError("文件为空或超过 8 MB")
    if not name.endswith(".zip"):
        candidates = [(name, raw)]
    else:
        candidates = []
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos = z.infolist()
            if len(infos) > 3000 or sum(i.file_size for i in infos) > 32 * 1024 * 1024:
                raise ValueError("压缩包解压后过大")
            seen = set()
            for i in infos:
                path = PurePosixPath(i.filename)
                if (
                    path.is_absolute()
                    or "\\" in i.filename
                    or ":" in i.filename
                    or ".." in path.parts
                    or stat.S_ISLNK(i.external_attr >> 16)
                    or i.filename in seen
                ):
                    raise ValueError("压缩包路径无效或重复")
                seen.add(i.filename)
                if not i.is_dir() and i.file_size <= 512 * 1024 and permitted(path):
                    candidates.append((i.filename, z.read(i)))
    files = {}
    for filename, content in candidates:
        if not permitted(PurePosixPath(filename)) or len(content) > 512 * 1024 or b"\0" in content:
            continue
        try:
            body = content.decode("utf-8-sig")
        except UnicodeError:
            continue
        if body.strip() and not KEY_VALUE.search(body):
            files[filename] = (hashlib.sha256(content).hexdigest(), body)
    if not files:
        raise ValueError("没有可索引的安全 UTF-8 文本")
    return files


def permitted(path):
    return (
        not path.is_absolute()
        and ".." not in path.parts
        and len(str(path)) <= 500
        and not any(x.startswith(".") or x.lower() in IGNORE for x in path.parts)
        and path.suffix.lower() in SUFFIXES
        and not SENSITIVE.search(str(path))
        and ".min." not in path.name
    )


def index_snapshot(db, pid, source, kind, digest, files, sha=""):
    from .content import index_content

    project = checked_content(db, pid, "project")
    previous = db.scalar(
        select(ProjectSnapshot).where(
            ProjectSnapshot.project_id == pid,
            ProjectSnapshot.source == source,
            ProjectSnapshot.kind == kind,
            ProjectSnapshot.active.is_(True),
        )
    )
    if previous and previous.digest == digest:
        return previous
    row = ProjectSnapshot(project_id=pid, source=source, kind=kind, digest=digest, commit_sha=sha)
    db.add(row)
    if previous:
        previous.active = False
    db.flush()
    old_lines = {}
    if previous:
        old_lines = {
            (e.path, e.content_sha256, e.line_start): e.id
            for e in db.execute(
                select(Evidence.path, Evidence.content_sha256, Evidence.line_start, Evidence.id).where(
                    Evidence.snapshot_id == previous.id
                )
            )
        }
    for path, (file_digest, body) in files.items():
        if (path, file_digest, 1) in old_lines:
            db.execute(
                insert(Evidence).from_select(
                    ["snapshot_id", "path", "line_start", "line_end", "content_sha256", "body"],
                    select(
                        literal(row.id),
                        Evidence.path,
                        Evidence.line_start,
                        Evidence.line_end,
                        Evidence.content_sha256,
                        Evidence.body,
                    ).where(Evidence.snapshot_id == previous.id, Evidence.path == path),
                )
            )
            continue
        lines = body.splitlines()
        for i in range(0, len(lines), 40):
            db.add(
                Evidence(
                    snapshot_id=row.id,
                    path=path,
                    line_start=i + 1,
                    line_end=min(i + 40, len(lines)),
                    body="\n".join(lines[i : i + 40]),
                    content_sha256=file_digest,
                )
            )
    db.flush()
    if old_lines:
        remap = {
            old_lines[key]: eid
            for path, digest, start, eid in db.execute(
                select(Evidence.path, Evidence.content_sha256, Evidence.line_start, Evidence.id).where(
                    Evidence.snapshot_id == row.id
                )
            )
            if (key := (path, digest, start)) in old_lines
        }
        for link in db.scalars(select(ProjectLink).where(ProjectLink.project_id == pid)):
            link.evidence_ids = [remap.get(i, i) for i in link.evidence_ids]
    index_content(db, project)
    return row


@router.post("/{pid}/sources")
async def source(
    pid: int,
    file: UploadFile = File(...),
    kind: Literal["source", "resume", "report", "notes", "official"] = Form("source"),
    db: Session = Depends(get_db),
):
    checked_content(db, pid, "project")
    name = Path((file.filename or "source").replace("\\", "/")).name
    if len(name) > 240:
        raise HTTPException(422, "文件名过长")
    raw = await file.read(LIMIT + 1)
    try:
        files = source_files(name, raw)
    except (ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        raise HTTPException(422, "文件格式、内容或大小不符合索引要求") from e
    row = index_snapshot(db, pid, name, kind, hashlib.sha256(raw).hexdigest(), files)
    db.commit()
    return serialize(row)


def github_bytes(url, limit):
    with httpx.stream(
        "GET",
        url,
        timeout=15,
        follow_redirects=False,
        trust_env=False,
        proxy=os.getenv("HTTPS_PROXY") or os.getenv("https_proxy"),
        headers={"User-Agent": "margin-workspace"},
    ) as r:
        r.raise_for_status()
        raw = bytearray()
        for block in r.iter_bytes(chunk_size=64 * 1024):
            raw.extend(block)
            if len(raw) > limit:
                raise ValueError("GitHub 资料超过限制")
        return bytes(raw)


def check_github(db, pid):
    p = db.get(ProjectProfile, pid)
    if not p or not p.github_repo or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", p.github_repo):
        raise HTTPException(422, "请先保存 GitHub 仓库 owner/repo")
    repo = p.github_repo
    try:
        sha = json.loads(github_bytes(f"https://api.github.com/repos/{repo}/commits/HEAD", 2 * 1024 * 1024))[
            "sha"
        ]
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("提交无效")
        row = db.scalar(
            select(ProjectSnapshot).where(
                ProjectSnapshot.project_id == pid,
                ProjectSnapshot.source == repo,
                ProjectSnapshot.active.is_(True),
                ProjectSnapshot.commit_sha == sha,
            )
        )
        if not row:
            files = source_files(
                "github.zip", github_bytes(f"https://codeload.github.com/{repo}/zip/{sha}", LIMIT)
            )
            row = index_snapshot(
                db, pid, repo, "github", sha, {k.split("/", 1)[-1]: v for k, v in files.items()}, sha
            )
        p.check_result = "已同步"
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, TypeError, KeyError, zipfile.BadZipFile) as exc:
        p.checked_at = datetime.now(UTC).isoformat()
        p.check_result = "下载或解析失败"
        db.commit()
        raise HTTPException(422, p.check_result) from exc
    p.checked_at = datetime.now(UTC).isoformat()
    db.commit()
    return serialize(row)


@router.post("/{pid}/check", status_code=202)
def manual_check(pid: int, db: Session = Depends(get_db)):
    checked_content(db, pid, "project")
    p = db.get(ProjectProfile, pid)
    if not p or not p.github_repo:
        raise HTTPException(422, "请先保存 GitHub 仓库 owner/repo")
    p.check_result = "等待同步"
    db.commit()
    return {"status": "queued"}


def scheduled_checks(stop: threading.Event):
    startup = True
    while not stop.is_set():
        with SessionLocal() as db:
            rows = db.scalars(
                select(ProjectProfile)
                .join(Content, Content.id == ProjectProfile.project_id)
                .where(
                    Content.deleted_at.is_(None),
                    (ProjectProfile.check_interval != "off") | (ProjectProfile.check_result == "等待同步"),
                )
            ).all()
            for p in rows:
                if stop.is_set():
                    return
                try:
                    if p.check_result == "等待同步":
                        pass
                    elif p.check_interval == "startup":
                        if not startup:
                            continue
                    elif p.checked_at and datetime.fromisoformat(p.checked_at) + timedelta(
                        days=7 if p.check_interval == "weekly" else 1
                    ) > datetime.now(UTC):
                        continue
                    check_github(db, p.project_id)
                except (HTTPException, ValueError):
                    db.rollback()
        startup = False
        stop.wait(5)


@router.get("/{pid}/evidence")
def evidence(
    pid: int, q: str = Query("", max_length=200), offset: int = Query(0, ge=0), db: Session = Depends(get_db)
):
    checked_content(db, pid, "project")
    query = evidence_query(pid)
    if q.strip():
        query = query.where(
            Evidence.body.icontains(q.strip(), autoescape=True)
            | Evidence.path.icontains(q.strip(), autoescape=True)
        )
    return [serialize(e) for e in db.scalars(query.order_by(Evidence.id).offset(offset).limit(40))]


@router.get("/{pid}/evidence/{eid}")
def cited(pid: int, eid: int, db: Session = Depends(get_db)):
    checked_content(db, pid, "project")
    e = db.scalar(evidence_query(pid, False).where(Evidence.id == eid))
    if not e:
        raise HTTPException(404, "证据不存在")
    return {**serialize(e), "snapshot": serialize(db.get(ProjectSnapshot, e.snapshot_id))}


class LinkIn(BaseModel):
    question_id: int
    target: bool = False
    confirmed: bool = False
    evidence_ids: list[int] = Field(default_factory=list, max_length=30)


@router.put("/{pid}/links")
def link(pid: int, data: LinkIn, db: Session = Depends(get_db)):
    checked_content(db, pid, "project")
    checked_content(db, data.question_id, "question")
    if data.evidence_ids and set(
        db.scalars(
            evidence_query(pid).with_only_columns(Evidence.id).where(Evidence.id.in_(data.evidence_ids))
        )
    ) != set(data.evidence_ids):
        raise HTTPException(422, "证据无效或不属于当前项目")
    row = db.scalar(
        select(ProjectLink).where(ProjectLink.project_id == pid, ProjectLink.question_id == data.question_id)
    )
    if not row:
        row = ProjectLink(project_id=pid)
        db.add(row)
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    db.commit()
    return serialize(row)


@router.get("/{pid}/training")
def training(pid: int, db: Session = Depends(get_db)):
    from .answer_models import AnswerEntry, AnswerRevision, ExtraProject

    belongs = (AnswerEntry.project_id == pid) | AnswerEntry.id.in_(
        select(ExtraProject.entry_id).where(ExtraProject.project_id == pid)
    )

    checked_content(db, pid, "project")
    linked = db.execute(
        select(ProjectLink, Content.title, PersonalState.mastery)
        .join(Content, Content.id == ProjectLink.question_id)
        .outerjoin(PersonalState, PersonalState.content_id == Content.id)
        .where(ProjectLink.project_id == pid, Content.deleted_at.is_(None))
    ).all()
    approved_rows = db.execute(
        select(AnswerEntry.question_id, AnswerRevision.provenance)
        .join(
            AnswerRevision,
            (AnswerRevision.answer_entry_id == AnswerEntry.id)
            & (AnswerRevision.revision_number == AnswerEntry.current_revision),
        )
        .where(belongs, AnswerEntry.status == "approved")
    ).all()
    approved = {qid for qid, _ in approved_rows}
    targets = {association.question_id for association, _, _ in linked if association.target}
    confirmed = {association.question_id for association, _, _ in linked if association.confirmed}
    all_answers = set(
        db.scalars(select(AnswerEntry.question_id).where(belongs, AnswerEntry.status != "archived"))
    )
    live_ids = set(db.scalars(evidence_query(pid).with_only_columns(Evidence.id)))
    cited_by_question = {qid: set() for qid, _ in approved_rows}
    for qid, provenance in approved_rows:
        cited_by_question[qid].update(provenance.get("evidence_ids", []))
    historic = set().union(*cited_by_question.values()) - live_ids if cited_by_question else set()
    still_valid = set()
    if historic:
        fields = (
            ProjectSnapshot.source,
            ProjectSnapshot.kind,
            Evidence.path,
            Evidence.content_sha256,
            Evidence.line_start,
        )
        active_keys = set(db.execute(evidence_query(pid).with_only_columns(*fields)))
        for eid, *key in db.execute(
            evidence_query(pid, False)
            .where(Evidence.id.in_(historic))
            .with_only_columns(Evidence.id, *fields)
        ):
            if tuple(key) in active_keys:
                still_valid.add(eid)
    items = [
        {
            **serialize(association),
            "title": t,
            "mastery": m or 0,
            "has_approved_answer": association.question_id in approved,
            "has_answer": association.question_id in all_answers,
            "stale_evidence": bool(set(association.evidence_ids) - live_ids),
            "stale_answer": bool(
                cited_by_question.get(association.question_id, set()) - live_ids - still_valid
            ),
        }
        for association, t, m in linked
    ]
    return {
        "items": items,
        "confirmed": len(confirmed),
        "approved": len(approved & confirmed),
        "mastered": sum(x["confirmed"] and x["mastery"] >= 3 for x in items),
        "coverage": sum(x["target"] and x["confirmed"] and not x["stale_evidence"] for x in items)
        / len(targets)
        if targets
        else None,
        "stale": sum(x["stale_evidence"] or x["stale_answer"] for x in items),
        "answers": len(all_answers & confirmed),
        "sessions": db.scalar(
            select(func.count())
            .select_from(PracticeSession)
            .where(PracticeSession.filters["project_id"].as_integer() == pid)
        ),
    }


@router.get("/{pid}/export")
def project_export(pid: int, include_sources: bool = False, db: Session = Depends(get_db)):
    result = profile(pid, db)
    result["training"] = training(pid, db)
    if include_sources:
        result["evidence"] = [serialize(e) for e in db.scalars(evidence_query(pid, False))]
    return result


class ImportDocumentIn(BaseModel):
    import_id: int
    version: str = Field(pattern=r"^[a-f0-9]{32}$")
    kind: Literal["resume", "report", "notes", "official"] = "notes"


@router.post("/{pid}/documents")
def import_document(pid: int, data: ImportDocumentIn, db: Session = Depends(get_db)):
    from .document_ir import read_ir
    from .models import Attachment

    checked_content(db, pid, "project")
    ir = read_ir(db, data.import_id, data.version)
    attachment = db.get(Attachment, ir["attachment_id"])
    if not attachment:
        raise HTTPException(404, "资料不存在")
    blocks = ir["blocks"]
    body = "\n".join(b["raw_text"] for b in blocks)
    if not body.strip() or len(body.encode()) > LIMIT or KEY_VALUE.search(body):
        raise HTTPException(422, "资料为空、超过大小限制或包含敏感凭据")
    digest = hashlib.sha256(body.encode()).hexdigest()
    row = index_snapshot(
        db,
        pid,
        attachment.name,
        data.kind,
        data.version,
        {f"import-{data.import_id}/{data.version}/{attachment.name}": (digest, body)},
    )
    db.commit()
    return serialize(row)
