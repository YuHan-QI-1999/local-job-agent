from __future__ import annotations

from app.db.session import get_connection


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  name TEXT NOT NULL,
  base_url TEXT,
  default_credibility REAL NOT NULL DEFAULT 0.5,
  enabled INTEGER NOT NULL DEFAULT 1,
  config_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_artifacts (
  id TEXT PRIMARY KEY,
  source_id TEXT REFERENCES sources(id),
  artifact_type TEXT NOT NULL,
  source_url TEXT,
  title TEXT,
  original_path TEXT NOT NULL,
  raw_text_path TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  imported_at TEXT NOT NULL,
  collected_at TEXT NOT NULL,
  license_note TEXT,
  user_visibility TEXT NOT NULL DEFAULT 'private'
);

CREATE TABLE IF NOT EXISTS source_snapshots (
  id TEXT PRIMARY KEY,
  artifact_id TEXT NOT NULL REFERENCES raw_artifacts(id) ON DELETE CASCADE,
  snapshot_type TEXT NOT NULL,
  snapshot_path TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  captured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence_items (
  id TEXT PRIMARY KEY,
  artifact_id TEXT NOT NULL REFERENCES raw_artifacts(id) ON DELETE CASCADE,
  item_type TEXT NOT NULL,
  company_id TEXT,
  role_id TEXT,
  title TEXT NOT NULL,
  body_text TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  published_at TEXT,
  credibility_base REAL NOT NULL DEFAULT 0.45,
  credibility_user REAL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence_chunks (
  id TEXT PRIMARY KEY,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
  chunk_index INTEGER NOT NULL,
  text TEXT NOT NULL,
  embedding_id TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS job_posts (
  id TEXT PRIMARY KEY,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id),
  title TEXT NOT NULL,
  company_name_raw TEXT,
  location TEXT,
  city TEXT,
  salary_text TEXT,
  education TEXT,
  experience TEXT,
  job_type TEXT,
  description TEXT NOT NULL,
  duties_json TEXT NOT NULL DEFAULT '[]',
  requirements_json TEXT NOT NULL DEFAULT '[]',
  nice_to_have_json TEXT NOT NULL DEFAULT '[]',
  skills_json TEXT NOT NULL DEFAULT '[]',
  source_url TEXT,
  posted_at TEXT,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'new',
  content_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_post_versions (
  id TEXT PRIMARY KEY,
  job_post_id TEXT NOT NULL REFERENCES job_posts(id) ON DELETE CASCADE,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
  content_hash TEXT NOT NULL,
  title TEXT NOT NULL,
  snapshot_json TEXT NOT NULL DEFAULT '{}',
  observed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resumes (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  artifact_id TEXT REFERENCES raw_artifacts(id),
  raw_text TEXT NOT NULL,
  profile_json TEXT NOT NULL DEFAULT '{}',
  target_direction TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resume_versions (
  id TEXT PRIMARY KEY,
  resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
  artifact_id TEXT REFERENCES raw_artifacts(id),
  version_type TEXT NOT NULL,
  summary TEXT NOT NULL,
  raw_text_hash TEXT NOT NULL,
  profile_json TEXT NOT NULL DEFAULT '{}',
  facts_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resume_facts (
  id TEXT PRIMARY KEY,
  resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
  fact_type TEXT NOT NULL,
  value TEXT NOT NULL,
  status TEXT NOT NULL,
  source TEXT,
  note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS match_reports (
  id TEXT PRIMARY KEY,
  resume_id TEXT NOT NULL REFERENCES resumes(id),
  job_post_id TEXT NOT NULL REFERENCES job_posts(id),
  evidence_item_id TEXT REFERENCES evidence_items(id),
  total_score REAL NOT NULL,
  category_scores_json TEXT NOT NULL DEFAULT '{}',
  hard_gaps_json TEXT NOT NULL DEFAULT '[]',
  skill_gaps_json TEXT NOT NULL DEFAULT '[]',
  evidence_gaps_json TEXT NOT NULL DEFAULT '[]',
  interview_risks_json TEXT NOT NULL DEFAULT '[]',
  matched_evidence_json TEXT NOT NULL DEFAULT '[]',
  recommendations_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS credibility_profiles (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  weights_json TEXT NOT NULL,
  is_default INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_settings (
  id TEXT PRIMARY KEY,
  provider TEXT NOT NULL,
  base_url TEXT NOT NULL,
  model TEXT NOT NULL,
  embedding_model TEXT NOT NULL,
  local_only INTEGER NOT NULL DEFAULT 1,
  allow_remote_resume INTEGER NOT NULL DEFAULT 0,
  allow_remote_evidence INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_settings (
  id TEXT PRIMARY KEY,
  retriever TEXT NOT NULL DEFAULT 'lexical',
  vector_store TEXT NOT NULL DEFAULT 'none',
  embedding_provider TEXT NOT NULL DEFAULT 'none',
  embedding_model TEXT,
  top_k INTEGER NOT NULL DEFAULT 5,
  min_score REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_indexes (
  id TEXT PRIMARY KEY,
  retriever TEXT NOT NULL,
  vector_store TEXT NOT NULL,
  embedding_model TEXT,
  chunk_count INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ready',
  last_built_at TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_embeddings (
  chunk_id TEXT PRIMARY KEY REFERENCES evidence_chunks(id) ON DELETE CASCADE,
  embedding_model TEXT NOT NULL,
  dimensions INTEGER NOT NULL,
  vector_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_tasks (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  query_json TEXT NOT NULL DEFAULT '{}',
  connector_ids_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'pending',
  found_count INTEGER NOT NULL DEFAULT 0,
  imported_count INTEGER NOT NULL DEFAULT 0,
  parsed_job_count INTEGER NOT NULL DEFAULT 0,
  error_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS search_task_items (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES search_tasks(id) ON DELETE CASCADE,
  source_url TEXT,
  title TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  evidence_item_id TEXT REFERENCES evidence_items(id),
  job_post_id TEXT REFERENCES job_posts(id),
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interview_reports (
  id TEXT PRIMARY KEY,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
  company TEXT,
  role TEXT,
  stages_json TEXT NOT NULL DEFAULT '[]',
  topics_json TEXT NOT NULL DEFAULT '[]',
  questions_json TEXT NOT NULL DEFAULT '[]',
  confidence_score REAL NOT NULL DEFAULT 0.5,
  generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS preparation_reports (
  id TEXT PRIMARY KEY,
  resume_id TEXT NOT NULL REFERENCES resumes(id),
  job_post_id TEXT NOT NULL REFERENCES job_posts(id),
  match_report_id TEXT REFERENCES match_reports(id),
  focus_topics_json TEXT NOT NULL DEFAULT '[]',
  risk_items_json TEXT NOT NULL DEFAULT '[]',
  action_items_json TEXT NOT NULL DEFAULT '[]',
  citations_json TEXT NOT NULL DEFAULT '[]',
  scope_json TEXT NOT NULL DEFAULT '{}',
  confidence_score REAL NOT NULL DEFAULT 0.5,
  generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
  id TEXT PRIMARY KEY,
  job_post_id TEXT NOT NULL REFERENCES job_posts(id),
  resume_id TEXT REFERENCES resumes(id),
  status TEXT NOT NULL DEFAULT 'draft',
  source_url TEXT,
  notes TEXT,
  materials_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resume_exports (
  id TEXT PRIMARY KEY,
  application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  resume_id TEXT NOT NULL REFERENCES resumes(id),
  job_post_id TEXT NOT NULL REFERENCES job_posts(id),
  format TEXT NOT NULL,
  content_path TEXT NOT NULL,
  content_text TEXT NOT NULL,
  guardrails_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resume_optimization_reports (
  id TEXT PRIMARY KEY,
  application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  resume_id TEXT NOT NULL REFERENCES resumes(id),
  job_post_id TEXT NOT NULL REFERENCES job_posts(id),
  direct_edits_json TEXT NOT NULL DEFAULT '[]',
  needs_confirmation_json TEXT NOT NULL DEFAULT '[]',
  forbidden_claims_json TEXT NOT NULL DEFAULT '[]',
  guardrails_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_events (
  id TEXT PRIMARY KEY,
  application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'todo',
  title TEXT NOT NULL,
  note TEXT,
  due_at TEXT,
  source_url TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_memory_items (
  id TEXT PRIMARY KEY,
  memory_type TEXT NOT NULL,
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  source TEXT,
  note TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


def init_db() -> None:
    conn = get_connection()
    try:
        conn.executescript(SCHEMA)
        ensure_schema_migrations(conn)
        conn.commit()
    finally:
        conn.close()


def ensure_schema_migrations(conn) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(preparation_reports)").fetchall()}
    if "scope_json" not in columns:
        conn.execute("ALTER TABLE preparation_reports ADD COLUMN scope_json TEXT NOT NULL DEFAULT '{}'")
    match_columns = {row["name"] for row in conn.execute("PRAGMA table_info(match_reports)").fetchall()}
    if "evidence_item_id" not in match_columns:
        conn.execute("ALTER TABLE match_reports ADD COLUMN evidence_item_id TEXT REFERENCES evidence_items(id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_post_versions (
          id TEXT PRIMARY KEY,
          job_post_id TEXT NOT NULL REFERENCES job_posts(id) ON DELETE CASCADE,
          evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
          content_hash TEXT NOT NULL,
          title TEXT NOT NULL,
          snapshot_json TEXT NOT NULL DEFAULT '{}',
          observed_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resume_versions (
          id TEXT PRIMARY KEY,
          resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
          artifact_id TEXT REFERENCES raw_artifacts(id),
          version_type TEXT NOT NULL,
          summary TEXT NOT NULL,
          raw_text_hash TEXT NOT NULL,
          profile_json TEXT NOT NULL DEFAULT '{}',
          facts_json TEXT NOT NULL DEFAULT '[]',
          created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rag_embeddings (
          chunk_id TEXT PRIMARY KEY REFERENCES evidence_chunks(id) ON DELETE CASCADE,
          embedding_model TEXT NOT NULL,
          dimensions INTEGER NOT NULL,
          vector_json TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_memory_items (
          id TEXT PRIMARY KEY,
          memory_type TEXT NOT NULL,
          key TEXT NOT NULL,
          value TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'active',
          source TEXT,
          note TEXT,
          metadata_json TEXT NOT NULL DEFAULT '{}',
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """
    )
