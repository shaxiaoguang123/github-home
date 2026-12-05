"""Persistent file and batch dispatch controls."""

import sqlalchemy as sa
from alembic import op

revision = "0016_scopes"
down_revision = "0015_dispatch"


def upgrade():
    op.create_table(
        "import_scopes",
        sa.Column("key", sa.String(90), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("limit", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("import_scopes")
