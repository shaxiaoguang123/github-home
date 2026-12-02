"""Versioned answer library. Preserve the original content and learning tables."""

from alembic import op

revision = "0002_answers"
down_revision = "0001_initial"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE answer_entries (
	id INTEGER NOT NULL,
	question_id INTEGER NOT NULL,
	project_id INTEGER,
	answer_type VARCHAR(16) NOT NULL,
	label VARCHAR(200) NOT NULL,
	origin_kind VARCHAR(64) NOT NULL,
	source_fingerprint VARCHAR(120),
	current_revision INTEGER NOT NULL,
	preferred BOOLEAN NOT NULL,
	locked BOOLEAN NOT NULL,
	visibility VARCHAR(12) NOT NULL,
	status VARCHAR(12) NOT NULL,
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (question_id, source_fingerprint),
	CHECK (answer_type IN ('source','ai','project','personal')),
	CHECK ((answer_type = 'project') = (project_id IS NOT NULL)),
	CHECK (visibility IN ('public','private')),
	CHECK (status IN ('draft','approved','archived')),
	FOREIGN KEY(question_id) REFERENCES contents (id) ON DELETE CASCADE,
	FOREIGN KEY(project_id) REFERENCES contents (id) ON DELETE RESTRICT
)""")
    op.execute("""CREATE INDEX ix_answer_entries_project_id ON answer_entries (project_id)""")
    op.execute("""CREATE INDEX ix_answer_entries_question_id ON answer_entries (question_id)""")
    op.execute(
        """CREATE UNIQUE INDEX one_preferred_answer ON answer_entries (question_id) WHERE preferred = 1"""
    )
    op.execute(
        """CREATE UNIQUE INDEX one_public_answer ON answer_entries (question_id) WHERE visibility = 'public'"""
    )
    op.execute("""CREATE TABLE answer_revisions (
	id INTEGER NOT NULL,
	answer_entry_id INTEGER NOT NULL,
	revision_number INTEGER NOT NULL,
	parent_revision_id INTEGER,
	body_md TEXT NOT NULL,
	oral_md TEXT NOT NULL,
	explanation_md TEXT NOT NULL,
	pitfalls_md TEXT NOT NULL,
	followups JSON NOT NULL,
	provenance JSON NOT NULL,
	created_by VARCHAR(16) NOT NULL,
	ai_run_id VARCHAR(80),
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (answer_entry_id, revision_number),
	FOREIGN KEY(answer_entry_id) REFERENCES answer_entries (id) ON DELETE CASCADE,
	FOREIGN KEY(parent_revision_id) REFERENCES answer_revisions (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE INDEX ix_answer_revisions_answer_entry_id ON answer_revisions (answer_entry_id)""")
    op.execute("""CREATE TABLE question_reflections (
	id INTEGER NOT NULL,
	question_id INTEGER NOT NULL,
	practice_session_id INTEGER,
	review_log_id INTEGER,
	referenced_answer_revision_id INTEGER,
	incorporated_into_revision_id INTEGER,
	body_md TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(question_id) REFERENCES contents (id) ON DELETE CASCADE,
	FOREIGN KEY(practice_session_id) REFERENCES practice_sessions (id) ON DELETE SET NULL,
	FOREIGN KEY(review_log_id) REFERENCES review_logs (id) ON DELETE SET NULL,
	FOREIGN KEY(referenced_answer_revision_id) REFERENCES answer_revisions (id) ON DELETE SET NULL,
	FOREIGN KEY(incorporated_into_revision_id) REFERENCES answer_revisions (id) ON DELETE SET NULL
)""")
    op.execute("""CREATE INDEX ix_question_reflections_question_id ON question_reflections (question_id)""")
    op.execute("""
        INSERT INTO answer_entries
            (question_id,answer_type,label,origin_kind,source_fingerprint,current_revision,
             preferred,locked,visibility,status,created_at,updated_at)
        SELECT id,'source','历史参考答案 · 来源待确认','legacy_unverified','legacy',1,0,0,
               CASE WHEN visibility='public' AND status='published' THEN 'public' ELSE 'private' END,
               'approved',created_at,updated_at
        FROM contents WHERE kind='question' AND (answer<>'' OR oral_answer<>'' OR explanation<>'' OR followups<>'' OR pitfalls<>'')
    """)
    op.execute("""
        INSERT INTO answer_revisions
            (answer_entry_id,revision_number,body_md,oral_md,explanation_md,pitfalls_md,followups,
             provenance,created_by,created_at)
        SELECT e.id,1,c.answer,c.oral_answer,c.explanation,c.pitfalls,
               CASE WHEN c.followups='' THEN json_array() ELSE json_array(c.followups) END,
               json_object('origin','legacy_unverified','content_id',c.id), 'migration',c.updated_at
        FROM answer_entries e JOIN contents c ON c.id=e.question_id
    """)


def downgrade():
    op.drop_table("question_reflections")
    op.drop_table("answer_revisions")
    op.drop_table("answer_entries")
