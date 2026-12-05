"""Private, durable AI work and immutable prompt revisions."""

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .models import Timestamp


class PromptVersion(Base, Timestamp):
    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("group_name", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    group_name: Mapped[str] = mapped_column(String(64))
    version: Mapped[int]
    system_prompt: Mapped[str] = mapped_column(Text)
    examples: Mapped[list] = mapped_column(JSON, default=list)


class AIJob(Base, Timestamp):
    __tablename__ = "ai_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    role: Mapped[str] = mapped_column(String(24))
    prompt_version_id: Mapped[int] = mapped_column(ForeignKey("prompt_versions.id"))
    prompt_snapshot: Mapped[dict] = mapped_column(JSON)
    model_snapshot: Mapped[dict] = mapped_column(JSON)
    payload: Mapped[dict] = mapped_column(JSON)
    units: Mapped[list] = mapped_column(JSON)
    results: Mapped[list] = mapped_column(JSON, default=list)
    runs: Mapped[list] = mapped_column(JSON, default=list)
    progress_done: Mapped[int] = mapped_column(default=0)
    progress_total: Mapped[int]
    max_calls: Mapped[int] = mapped_column(Integer)
    token_budget: Mapped[int] = mapped_column(Integer)
    error_code: Mapped[str] = mapped_column(String(64), default="")


class ProviderSchedule(Base):
    """Runtime settings are deliberately outside the immutable model snapshot."""

    __tablename__ = "provider_schedules"
    provider_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    revision: Mapped[int] = mapped_column(default=0)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    adaptive_limit: Mapped[int] = mapped_column(default=4)
    successes: Mapped[int] = mapped_column(default=0)
    cooldown_until: Mapped[float] = mapped_column(default=0.0)
    blocked: Mapped[str] = mapped_column(String(64), default="")


class Dispatch(Base):
    """One outbound attempt. Save the response before applying any business writes."""

    __tablename__ = "model_dispatches"
    __table_args__ = (UniqueConstraint("job_id", "attempt"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id", ondelete="CASCADE"), index=True)
    attempt: Mapped[int]
    unit: Mapped[int]
    provider_id: Mapped[str] = mapped_column(String(80), index=True)
    origin: Mapped[str] = mapped_column(String(300))
    quota_group: Mapped[str] = mapped_column(String(80))
    started: Mapped[float] = mapped_column(index=True)
    expires: Mapped[float]
    finished: Mapped[float | None]
    retry_at: Mapped[float | None]
    state: Mapped[str] = mapped_column(String(32), index=True)
    error: Mapped[str] = mapped_column(String(64), default="")
    response: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class ImportScope(Base):
    __tablename__ = "import_scopes"
    key: Mapped[str] = mapped_column(String(90), primary_key=True)
    revision: Mapped[int] = mapped_column(default=0)
    state: Mapped[str] = mapped_column(String(20), default="active")
    limit: Mapped[int] = mapped_column(default=0)
