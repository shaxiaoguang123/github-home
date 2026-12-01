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
