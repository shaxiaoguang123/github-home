"""Immutable prompt versions and recoverable AI jobs."""

import sqlalchemy as sa
from alembic import op

revision = "0003_ai"
down_revision = "0002_answers"
branch_labels = None
depends_on = None


def timestamps():
    return [
        sa.Column(name, sa.DateTime(timezone=True), nullable=False) for name in ("created_at", "updated_at")
    ]


def upgrade():
    op.create_table(
        "prompt_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("group_name", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("system_prompt", sa.Text, nullable=False),
        sa.Column("examples", sa.JSON, nullable=False),
        *timestamps(),
        sa.UniqueConstraint("group_name", "version"),
    )
    op.create_table(
        "ai_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("prompt_version_id", sa.Integer, sa.ForeignKey("prompt_versions.id"), nullable=False),
        *[
            sa.Column(name, sa.JSON, nullable=False)
            for name in ("prompt_snapshot", "model_snapshot", "payload", "units", "results", "runs")
        ],
        sa.Column("progress_done", sa.Integer, nullable=False),
        sa.Column("progress_total", sa.Integer, nullable=False),
        sa.Column("max_calls", sa.Integer, nullable=False),
        sa.Column("token_budget", sa.Integer, nullable=False),
        sa.Column("error_code", sa.String(64), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_ai_jobs_status", "ai_jobs", ["status"])


def downgrade():
    op.drop_table("ai_jobs")
    op.drop_table("prompt_versions")
