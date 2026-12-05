"""Durable model admission and response checkpoints."""

import sqlalchemy as sa
from alembic import op

revision = "0015_dispatch"
down_revision = "0014_category_aliases"


def upgrade():
    op.create_table(
        "provider_schedules",
        sa.Column("provider_id", sa.String(80), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("adaptive_limit", sa.Integer(), nullable=False),
        sa.Column("successes", sa.Integer(), nullable=False),
        sa.Column("cooldown_until", sa.Float(), nullable=False),
        sa.Column("blocked", sa.String(64), nullable=False),
    )
    op.create_table(
        "model_dispatches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("ai_jobs.id", ondelete="CASCADE")),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("unit", sa.Integer(), nullable=False),
        sa.Column("provider_id", sa.String(80), nullable=False),
        sa.Column("origin", sa.String(300), nullable=False),
        sa.Column("quota_group", sa.String(80), nullable=False),
        sa.Column("started", sa.Float(), nullable=False),
        sa.Column("expires", sa.Float(), nullable=False),
        sa.Column("finished", sa.Float()),
        sa.Column("retry_at", sa.Float()),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("error", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON()),
        sa.UniqueConstraint("job_id", "attempt"),
    )
    for name in ("job_id", "provider_id", "started", "state"):
        op.create_index("ix_model_dispatches_" + name, "model_dispatches", [name])


def downgrade():
    op.drop_table("model_dispatches")
    op.drop_table("provider_schedules")
