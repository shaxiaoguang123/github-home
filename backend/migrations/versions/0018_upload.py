"""Private upload manifests and resumable chunks."""

import sqlalchemy as sa
from alembic import op

revision = "0018_upload"
down_revision = "0017_format"


def upgrade():
    op.create_table(
        "intake_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch", sa.String(36), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("received", sa.Integer(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("import_id", sa.Integer(), sa.ForeignKey("import_jobs.id", ondelete="SET NULL")),
        sa.Column("duplicate", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_intake_files_batch", "intake_files", ["batch"])
    op.create_table(
        "intake_parts",
        sa.Column(
            "file_id", sa.Integer(), sa.ForeignKey("intake_files.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("offset", sa.Integer(), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
    )


def downgrade():
    op.drop_table("intake_parts")
    op.drop_table("intake_files")
