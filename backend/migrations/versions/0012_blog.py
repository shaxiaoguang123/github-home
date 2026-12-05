"""Keep an independent article and the note version explicitly copied into it."""

import sqlalchemy as sa
from alembic import op

revision = "0012_blog"
down_revision = "0011_task_preset"


def upgrade():
    op.create_table(
        "blog_snapshots",
        sa.Column(
            "note_id", sa.Integer(), sa.ForeignKey("contents.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "article_id",
            sa.Integer(),
            sa.ForeignKey("contents.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("note_version", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("blog_snapshots")
