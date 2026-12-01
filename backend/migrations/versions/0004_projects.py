"""Private project snapshots, question links and atomic import receipts."""
from alembic import op

revision="0004_projects"
down_revision="0003_ai"
branch_labels=depends_on=None


def upgrade():
    op.execute("""CREATE TABLE import_receipts (
	import_id INTEGER NOT NULL,
	"key" VARCHAR(128) NOT NULL,
	fingerprint VARCHAR(64) NOT NULL,
	result JSON NOT NULL,
	PRIMARY KEY (import_id, "key"),
	FOREIGN KEY(import_id) REFERENCES import_jobs (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE TABLE import_reviews (
	import_id INTEGER NOT NULL,
	version INTEGER NOT NULL,
	document_version VARCHAR(100) NOT NULL,
	drafts JSON NOT NULL,
	unassigned JSON NOT NULL,
	ignored JSON NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (import_id),
	FOREIGN KEY(import_id) REFERENCES import_jobs (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE TABLE project_links (
	id INTEGER NOT NULL,
	project_id INTEGER NOT NULL,
	question_id INTEGER NOT NULL,
	confirmed BOOLEAN NOT NULL,
	target BOOLEAN NOT NULL,
	evidence_ids JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (project_id, question_id),
	FOREIGN KEY(project_id) REFERENCES contents (id) ON DELETE CASCADE,
	FOREIGN KEY(question_id) REFERENCES contents (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE INDEX ix_project_links_project_id ON project_links (project_id)""")
    op.execute("""CREATE INDEX ix_project_links_question_id ON project_links (question_id)""")
    op.execute("""CREATE TABLE project_profiles (
	project_id INTEGER NOT NULL,
	dossier TEXT NOT NULL,
	contribution TEXT NOT NULL,
	github_repo VARCHAR(180) NOT NULL,
	check_interval VARCHAR(10) NOT NULL,
	checked_at VARCHAR(40) NOT NULL,
	check_result VARCHAR(80) NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (project_id),
	FOREIGN KEY(project_id) REFERENCES contents (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE TABLE project_snapshots (
	id INTEGER NOT NULL,
	project_id INTEGER NOT NULL,
	source VARCHAR(255) NOT NULL,
	kind VARCHAR(20) NOT NULL,
	digest VARCHAR(64) NOT NULL,
	active BOOLEAN NOT NULL,
	commit_sha VARCHAR(40) NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(project_id) REFERENCES contents (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE INDEX ix_project_snapshots_project_id ON project_snapshots (project_id)""")
    op.execute("""CREATE TABLE project_evidence (
	id INTEGER NOT NULL,
	snapshot_id INTEGER NOT NULL,
	path VARCHAR(512) NOT NULL,
	line_start INTEGER NOT NULL,
	line_end INTEGER NOT NULL,
	content_sha256 VARCHAR(64) NOT NULL,
	body TEXT NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(snapshot_id) REFERENCES project_snapshots (id) ON DELETE CASCADE
)""")
    op.execute("""CREATE INDEX ix_project_evidence_snapshot_id ON project_evidence (snapshot_id)""")


def downgrade():
    op.drop_table("project_evidence")
    op.drop_table("project_snapshots")
    op.drop_table("project_profiles")
    op.drop_table("project_links")
    op.drop_table("import_reviews")
    op.drop_table("import_receipts")
