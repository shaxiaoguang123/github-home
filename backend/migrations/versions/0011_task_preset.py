"""Add a nullable reference in place so task history and incoming keys survive."""

from alembic import op

revision = "0011_task_preset"
down_revision = "0010_presets"


def upgrade():
    op.execute(
        "ALTER TABLE tasks ADD COLUMN preset_id INTEGER REFERENCES practice_presets(id) ON DELETE SET NULL"
    )


def downgrade():
    op.drop_column("tasks", "preset_id")
