"""Fence worker attempts and retain immutable revision attachments."""

import json
import re

import sqlalchemy as sa
from alembic import op

revision = "0005_integrity"
down_revision = "0004_projects"
branch_labels = depends_on = None


def upgrade():
    for table in ("import_jobs", "ai_jobs"):
        op.add_column(table, sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "content_create_receipts",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column(
            "content_id", sa.Integer(), sa.ForeignKey("contents.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
    )
    op.create_table(
        "public_file_reuse",
        sa.Column(
            "attachment_id",
            sa.Integer(),
            sa.ForeignKey("attachments.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    links = op.create_table(
        "revision_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "attachment_id",
            sa.Integer(),
            sa.ForeignKey("attachments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("revision_id", sa.Integer(), sa.ForeignKey("content_revisions.id", ondelete="CASCADE")),
        sa.Column(
            "answer_revision_id", sa.Integer(), sa.ForeignKey("answer_revisions.id", ondelete="CASCADE")
        ),
        sa.CheckConstraint("(revision_id IS NULL) != (answer_revision_id IS NULL)"),
    )
    op.create_index("ix_revision_files_attachment_id", "revision_files", ["attachment_id"])
    conn = op.get_bind()
    floor = conn.scalar(
        sa.text("SELECT MAX(CAST(entity_id AS INTEGER)) FROM audit_logs WHERE action='content.purge'")
    )
    if floor:
        conn.execute(
            sa.text("INSERT INTO site_settings (key,value) VALUES ('purged_content_id_floor',:floor)"),
            {"floor": json.dumps(floor)},
        )
    files = dict(conn.execute(sa.text("SELECT id,created_at FROM attachments")).all())
    # Iterate one immutable snapshot at a time. A later reuse of a deleted file ID is not its original file.
    for rid, raw, at in conn.execute(sa.text("SELECT id,snapshot,created_at FROM content_revisions")):
        doc = json.loads(raw)
        ids = set(doc.get("attachment_ids", [])) | set(
            map(int, re.findall(r"/api/files/(\d+)/download", raw))
        )
        for fid in ids:
            if fid in files and files[fid] <= at:
                conn.execute(links.insert().values(attachment_id=fid, revision_id=rid))
    for row in conn.execute(
        sa.text(
            "SELECT id,body_md,oral_md,explanation_md,pitfalls_md,followups,created_at FROM answer_revisions"
        )
    ):
        for fid in set(map(int, re.findall(r"/api/files/(\d+)/download", " ".join(row[1:-1])))):
            if fid in files and files[fid] <= row[-1]:
                conn.execute(links.insert().values(attachment_id=fid, answer_revision_id=row[0]))


def downgrade():
    op.drop_table("public_file_reuse")
    op.drop_table("revision_files")
    op.drop_table("content_create_receipts")
    for table in ("import_jobs", "ai_jobs"):
        op.drop_column(table, "attempt")
