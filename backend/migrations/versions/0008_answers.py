"""Rank independent answers and link additional projects without rewriting revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0008_answers"
down_revision = "0007_question_sources"


def upgrade():
    op.add_column("answer_entries", sa.Column("stars", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "answer_extra_projects",
        sa.Column(
            "entry_id", sa.Integer(), sa.ForeignKey("answer_entries.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "project_id", sa.Integer(), sa.ForeignKey("contents.id", ondelete="RESTRICT"), primary_key=True
        ),
    )


def downgrade():
    op.drop_table("answer_extra_projects")
    op.drop_column("answer_entries", "stars")
