"""Retain private question evidence independently of optional answers."""

import json

import sqlalchemy as sa
from alembic import op

revision = "0007_question_sources"
down_revision = "0006_research"
branch_labels = depends_on = None


def upgrade():
    table = op.create_table(
        "question_document_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "question_id", sa.Integer(), sa.ForeignKey("contents.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "import_id", sa.Integer(), sa.ForeignKey("import_jobs.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("document_version", sa.String(100), nullable=False),
        sa.Column("question_block_ids", sa.JSON(), nullable=False),
        sa.Column("answer_block_ids", sa.JSON(), nullable=False),
    )
    op.create_index("ix_question_document_sources_question_id", table.name, ["question_id"])
    connection = op.get_bind()
    old = connection.execute(
        sa.text(
            "SELECT a.question_id, r.provenance FROM answer_entries a JOIN answer_revisions r "
            "ON a.id=r.answer_entry_id WHERE a.origin_kind='document' AND a.answer_type='source' "
            "AND r.revision_number=1"
        )
    )
    for qid, value in old:
        src = json.loads(value)
        connection.execute(
            table.insert().values(
                question_id=qid,
                import_id=src["document_id"],
                document_version=src["document_version"],
                question_block_ids=src["question_block_ids"],
                answer_block_ids=src["block_ids"],
            )
        )


def downgrade():
    op.drop_table("question_document_sources")
