"""Preserve content IDs, original kinds, metadata and public routes."""

import sqlalchemy as sa
from alembic import op

revision = "0009_notebooks"
down_revision = "0008_answers"


def upgrade():
    op.create_table(
        "notebook_folders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("notebook_folders.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_table(
        "note_locations",
        sa.Column(
            "content_id", sa.Integer(), sa.ForeignKey("contents.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("folder_id", sa.Integer(), sa.ForeignKey("notebook_folders.id", ondelete="RESTRICT")),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    db = op.get_bind()
    for i, (kind, name) in enumerate(
        [("note", "技术笔记"), ("algorithm", "算法笔记"), ("interview", "面试复盘")], 1
    ):
        if db.scalar(sa.text("SELECT count(*) FROM contents WHERE kind=:k"), dict(k=kind)):
            db.execute(
                sa.text("INSERT INTO notebook_folders(id,name,position) VALUES (:i,:name,:i)"),
                dict(i=i, name=name),
            )
            db.execute(
                sa.text("INSERT INTO note_locations SELECT id,:i,id FROM contents WHERE kind=:k"),
                dict(i=i, k=kind),
            )


def downgrade():
    op.drop_table("note_locations")
    op.drop_table("notebook_folders")
