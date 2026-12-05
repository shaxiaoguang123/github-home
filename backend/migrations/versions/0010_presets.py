"""Private reusable practice options."""

import sqlalchemy as sa
from alembic import op

revision = "0010_presets"
down_revision = "0009_notebooks"


def upgrade():
    op.create_table(
        "practice_presets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("options", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("practice_presets")
