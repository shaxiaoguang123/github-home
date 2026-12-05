"""Keep original ranges, Markdown candidates, checks and adoption history."""

import sqlalchemy as sa
from alembic import op

revision = "0017_format"
down_revision = "0016_scopes"


def upgrade():
    op.create_table(
        "import_format_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "import_id", sa.Integer(), sa.ForeignKey("import_jobs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("document_version", sa.String(100), nullable=False),
        sa.Column("candidate", sa.String(160), nullable=False),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("import_format_revisions.id")),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("ai_jobs.id", ondelete="SET NULL")),
        sa.Column("question_id", sa.Integer(), sa.ForeignKey("contents.id", ondelete="SET NULL")),
        sa.Column("actor", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.Column("rules", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_import_format_revisions_import_id", "import_format_revisions", ["import_id"])


def downgrade():
    op.drop_table("import_format_revisions")
