"""Private project evidence and import review records."""

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .models import Timestamp


class ImportReview(Base, Timestamp):
    __tablename__ = "import_reviews"
    import_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(default=1)
    document_version: Mapped[str] = mapped_column(String(100))
    drafts: Mapped[list] = mapped_column(JSON, default=list)
    unassigned: Mapped[list] = mapped_column(JSON, default=list)
    ignored: Mapped[list] = mapped_column(JSON, default=list)
    __mapper_args__ = {"version_id_col": version}


class ImportReceipt(Base):
    __tablename__ = "import_receipts"
    import_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


class ProjectProfile(Base, Timestamp):
    __tablename__ = "project_profiles"
    project_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), primary_key=True)
    dossier: Mapped[str] = mapped_column(Text, default="")
    contribution: Mapped[str] = mapped_column(Text, default="")
    github_repo: Mapped[str] = mapped_column(String(180), default="")
    check_interval: Mapped[str] = mapped_column(String(10), default="off")
    checked_at: Mapped[str] = mapped_column(String(40), default="")
    check_result: Mapped[str] = mapped_column(String(80), default="")


class ProjectSnapshot(Base, Timestamp):
    __tablename__ = "project_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(20))
    digest: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(default=True)
    commit_sha: Mapped[str] = mapped_column(String(40), default="")


class Evidence(Base):
    __tablename__ = "project_evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("project_snapshots.id", ondelete="CASCADE"), index=True
    )
    path: Mapped[str] = mapped_column(String(512))
    line_start: Mapped[int]
    line_end: Mapped[int]
    content_sha256: Mapped[str] = mapped_column(String(64))
    body: Mapped[str] = mapped_column(Text)


class ProjectLink(Base):
    __tablename__ = "project_links"
    __table_args__ = (UniqueConstraint("project_id", "question_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), index=True)
    confirmed: Mapped[bool] = mapped_column(default=False)
    target: Mapped[bool] = mapped_column(default=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)


class QuestionDocumentSource(Base):
    """Reviewed source ranges also survive when a question has no source answer."""

    __tablename__ = "question_document_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), index=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="RESTRICT"))
    document_version: Mapped[str] = mapped_column(String(100))
    question_block_ids: Mapped[list] = mapped_column(JSON)
    answer_block_ids: Mapped[list] = mapped_column(JSON)
    citations: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")


class FormatRevision(Base, Timestamp):
    """Private, append-only document formatting evidence."""

    __tablename__ = "import_format_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id", ondelete="CASCADE"), index=True)
    document_version: Mapped[str] = mapped_column(String(100))
    candidate: Mapped[str] = mapped_column(String(160))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("import_format_revisions.id"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id", ondelete="SET NULL"))
    question_id: Mapped[int | None] = mapped_column(ForeignKey("contents.id", ondelete="SET NULL"))
    actor: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(20))
    source: Mapped[dict] = mapped_column(JSON)
    draft: Mapped[dict] = mapped_column(JSON)
    issues: Mapped[list] = mapped_column(JSON)
    rules: Mapped[str] = mapped_column(String(24), default="markdown-2")


class IntakeFile(Base, Timestamp):
    __tablename__ = "intake_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(255))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    received: Mapped[int] = mapped_column(default=0)
    options: Mapped[dict] = mapped_column(JSON)
    import_id: Mapped[int | None] = mapped_column(ForeignKey("import_jobs.id", ondelete="SET NULL"))
    duplicate: Mapped[bool] = mapped_column(default=False)


class IntakePart(Base):
    __tablename__ = "intake_parts"
    file_id: Mapped[int] = mapped_column(ForeignKey("intake_files.id", ondelete="CASCADE"), primary_key=True)
    offset: Mapped[int] = mapped_column(primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes]
