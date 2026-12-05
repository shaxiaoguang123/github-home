"""Private answer library; immutable revisions belong to a single knowledge point."""

from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .db_types import UTCDateTime
from .models import Timestamp, utcnow


class AnswerEntry(Base, Timestamp):
    __tablename__ = "answer_entries"
    __table_args__ = (
        UniqueConstraint("question_id", "source_fingerprint"),
        CheckConstraint("answer_type IN ('source','ai','project','personal')"),
        CheckConstraint("(answer_type = 'project') = (project_id IS NOT NULL)"),
        CheckConstraint("visibility IN ('public','private')"),
        CheckConstraint("status IN ('draft','approved','archived')"),
        Index("one_preferred_answer", "question_id", unique=True, sqlite_where=text("preferred = 1")),
        Index("one_public_answer", "question_id", unique=True, sqlite_where=text("visibility = 'public'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("contents.id", ondelete="RESTRICT"), index=True)
    answer_type: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(200))
    origin_kind: Mapped[str] = mapped_column(String(64))
    source_fingerprint: Mapped[str | None] = mapped_column(String(120))
    current_revision: Mapped[int] = mapped_column(default=0)
    stars: Mapped[int] = mapped_column(default=0, server_default="0")
    preferred: Mapped[bool] = mapped_column(default=False)
    locked: Mapped[bool] = mapped_column(default=False)
    visibility: Mapped[str] = mapped_column(String(12), default="private")
    status: Mapped[str] = mapped_column(String(12), default="draft")


class AnswerRevision(Base):
    __tablename__ = "answer_revisions"
    __table_args__ = (UniqueConstraint("answer_entry_id", "revision_number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    answer_entry_id: Mapped[int] = mapped_column(
        ForeignKey("answer_entries.id", ondelete="CASCADE"), index=True
    )
    revision_number: Mapped[int]
    parent_revision_id: Mapped[int | None] = mapped_column(
        ForeignKey("answer_revisions.id", ondelete="SET NULL")
    )
    body_md: Mapped[str] = mapped_column(Text)
    oral_md: Mapped[str] = mapped_column(Text, default="")
    explanation_md: Mapped[str] = mapped_column(Text, default="")
    pitfalls_md: Mapped[str] = mapped_column(Text, default="")
    followups: Mapped[list] = mapped_column(JSON, default=list)
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(16))
    ai_run_id: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class QuestionReflection(Base):
    __tablename__ = "question_reflections"
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="CASCADE"), index=True)
    practice_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("practice_sessions.id", ondelete="SET NULL")
    )
    review_log_id: Mapped[int | None] = mapped_column(ForeignKey("review_logs.id", ondelete="SET NULL"))
    referenced_answer_revision_id: Mapped[int | None] = mapped_column(
        ForeignKey("answer_revisions.id", ondelete="SET NULL")
    )
    incorporated_into_revision_id: Mapped[int | None] = mapped_column(
        ForeignKey("answer_revisions.id", ondelete="SET NULL")
    )
    body_md: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class ExtraProject(Base):
    __tablename__ = "answer_extra_projects"
    entry_id: Mapped[int] = mapped_column(
        ForeignKey("answer_entries.id", ondelete="CASCADE"), primary_key=True
    )
    project_id: Mapped[int] = mapped_column(ForeignKey("contents.id", ondelete="RESTRICT"), primary_key=True)
