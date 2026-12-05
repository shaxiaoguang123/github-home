"""Record folder trash batches without removing any content."""

import sqlalchemy as sa
from alembic import op

revision = "0013_folder_trash"
down_revision = "0012_blog"


def upgrade():
    op.add_column("notebook_folders", sa.Column("trash_batch", sa.String(36), nullable=True))


def downgrade():
    op.drop_column("notebook_folders", "trash_batch")
