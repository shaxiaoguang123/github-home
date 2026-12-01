"""Persistent research briefs, events, source snapshots and private backlinks."""

from alembic import op

revision = "0006_research"
down_revision = "0005_integrity"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE research_runs (
	id INTEGER NOT NULL,
	request_key VARCHAR(64) NOT NULL,
	request_hash VARCHAR(64) NOT NULL,
	question TEXT NOT NULL,
	"plan" JSON NOT NULL,
	parent_id INTEGER,
	job_id INTEGER,
	version INTEGER NOT NULL,
	approved_hash VARCHAR(64) NOT NULL,
	selected JSON NOT NULL,
	report JSON NOT NULL,
	note_id INTEGER,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (request_key),
	FOREIGN KEY(parent_id) REFERENCES research_runs (id) ON DELETE SET NULL,
	UNIQUE (job_id),
	FOREIGN KEY(job_id) REFERENCES ai_jobs (id),
	FOREIGN KEY(note_id) REFERENCES contents (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE TABLE research_sources (
	id INTEGER NOT NULL,
	run_id INTEGER NOT NULL,
	kind VARCHAR(24) NOT NULL,
	title VARCHAR(500) NOT NULL,
	locator VARCHAR(1200) NOT NULL,
	content_id INTEGER,
	version_label VARCHAR(180) NOT NULL,
	body TEXT NOT NULL,
	digest VARCHAR(64) NOT NULL,
	"offset" INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (run_id, locator, digest),
	FOREIGN KEY(run_id) REFERENCES research_runs (id) ON DELETE CASCADE,
	FOREIGN KEY(content_id) REFERENCES contents (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE INDEX ix_research_sources_run_id ON research_sources (run_id)""")
    op.execute("""CREATE TABLE research_events (
	id INTEGER NOT NULL,
	run_id INTEGER NOT NULL,
	kind VARCHAR(48) NOT NULL,
	details JSON NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(run_id) REFERENCES research_runs (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE INDEX ix_research_events_run_id ON research_events (run_id)""")
    op.execute("""CREATE TABLE content_references (
	source_id INTEGER NOT NULL,
	target_id INTEGER NOT NULL,
	target_version INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (source_id, target_id),
	FOREIGN KEY(source_id) REFERENCES contents (id) ON DELETE CASCADE,
	FOREIGN KEY(target_id) REFERENCES contents (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE INDEX ix_content_references_target_id ON content_references (target_id)""")


def downgrade():
    op.drop_table("content_references")
    op.drop_table("research_events")
    op.drop_table("research_sources")
    op.drop_table("research_runs")
