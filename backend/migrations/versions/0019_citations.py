"""Retain verified citations with the private question source."""

import sqlalchemy as sa
from alembic import op

revision = "0019_citations"
down_revision = "0018_upload"


def upgrade():
    op.add_column(
        "question_document_sources",
        sa.Column("citations", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade():
    op.drop_column("question_document_sources", "citations")
