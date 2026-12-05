"""Keep private category aliases separate from public category projections."""

import sqlalchemy as sa
from alembic import op

revision = "0014_category_aliases"
down_revision = "0013_folder_trash"


def upgrade():
    op.create_table(
        "category_aliases",
        sa.Column("key", sa.String(480), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column(
            "category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
        ),
    )
    op.create_index("ix_category_aliases_category_id", "category_aliases", ["category_id"])


def downgrade():
    op.drop_table("category_aliases")
