from __future__ import annotations

from app.db.session import get_connection
from app.search_agent.career_site_catalog import seed_career_site_registry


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
  review_status TEXT NOT NULL DEFAULT 'inbox',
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

CREATE TABLE IF NOT EXISTS job_feedback (
  id TEXT PRIMARY KEY,
  job_post_id TEXT NOT NULL REFERENCES job_posts(id) ON DELETE CASCADE,
  target_id TEXT REFERENCES job_search_targets(id) ON DELETE SET NULL,
  feedback_type TEXT NOT NULL,
  reason TEXT,
  created_at TEXT NOT NULL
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

CREATE TABLE IF NOT EXISTS target_jobs (
  id TEXT PRIMARY KEY,
  job_post_id TEXT NOT NULL UNIQUE REFERENCES job_posts(id) ON DELETE CASCADE,
  resume_id TEXT REFERENCES resumes(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'considering',
  priority INTEGER NOT NULL DEFAULT 0,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS target_job_evidence (
  target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
  interview_report_id TEXT REFERENCES interview_reports(id) ON DELETE SET NULL,
  relevance_tier TEXT NOT NULL DEFAULT 'general',
  relevance_score REAL NOT NULL DEFAULT 0,
  match_reasons_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  PRIMARY KEY (target_job_id, evidence_item_id)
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

CREATE TABLE IF NOT EXISTS job_search_targets (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  preference_text TEXT,
  company_preferences_json TEXT NOT NULL DEFAULT '[]',
  roles_json TEXT NOT NULL DEFAULT '[]',
  cities_json TEXT NOT NULL DEFAULT '[]',
  salary_min_k INTEGER,
  salary_max_k INTEGER,
  experience TEXT,
  experiences_json TEXT NOT NULL DEFAULT '[]',
  education TEXT,
  candidate_type TEXT,
  candidate_types_json TEXT NOT NULL DEFAULT '[]',
  job_type TEXT,
  industries_json TEXT NOT NULL DEFAULT '[]',
  company_sizes_json TEXT NOT NULL DEFAULT '[]',
  work_modes_json TEXT NOT NULL DEFAULT '[]',
  include_keywords_json TEXT NOT NULL DEFAULT '[]',
  exclude_keywords_json TEXT NOT NULL DEFAULT '[]',
  role_aliases_json TEXT NOT NULL DEFAULT '[]',
  locked_keywords_json TEXT NOT NULL DEFAULT '[]',
  suggested_keywords_json TEXT NOT NULL DEFAULT '[]',
  search_mode TEXT NOT NULL DEFAULT 'balanced',
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS target_companies (
  id TEXT PRIMARY KEY,
  target_id TEXT REFERENCES job_search_targets(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  aliases_json TEXT NOT NULL DEFAULT '[]',
  official_url TEXT,
  career_url TEXT,
  target_keywords_json TEXT NOT NULL DEFAULT '[]',
  fit_reason TEXT,
  fit_score REAL NOT NULL DEFAULT 0,
  discovery_status TEXT NOT NULL DEFAULT 'suggested',
  career_access TEXT NOT NULL DEFAULT 'unknown',
  career_url_source TEXT NOT NULL DEFAULT 'unknown',
  last_error TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS career_site_registry (
  company_name TEXT PRIMARY KEY,
  career_url TEXT NOT NULL,
  search_url_template TEXT,
  status TEXT NOT NULL DEFAULT 'verified',
  supports_detail INTEGER NOT NULL DEFAULT 1,
  success_count INTEGER NOT NULL DEFAULT 0,
  failure_count INTEGER NOT NULL DEFAULT 0,
  last_checked_at TEXT,
  last_success_at TEXT,
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_plans (
  id TEXT PRIMARY KEY,
  target_id TEXT NOT NULL REFERENCES job_search_targets(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft',
  estimated_pages INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS search_plan_steps (
  id TEXT PRIMARY KEY,
  plan_id TEXT NOT NULL REFERENCES search_plans(id) ON DELETE CASCADE,
  step_order INTEGER NOT NULL DEFAULT 0,
  connector_id TEXT NOT NULL,
  mode TEXT NOT NULL,
  label TEXT NOT NULL,
  query_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  task_id TEXT REFERENCES search_tasks(id),
  requires_user_action INTEGER NOT NULL DEFAULT 0,
  user_action_reason TEXT,
  result_count INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_search_runs (
  id TEXT PRIMARY KEY,
  target_id TEXT NOT NULL REFERENCES job_search_targets(id) ON DELETE CASCADE,
  plan_id TEXT NOT NULL REFERENCES search_plans(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'created',
  summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS automation_policies (
  id TEXT PRIMARY KEY,
  target_id TEXT NOT NULL UNIQUE REFERENCES job_search_targets(id) ON DELETE CASCADE,
  enabled INTEGER NOT NULL DEFAULT 0,
  run_time_local TEXT NOT NULL DEFAULT '09:00',
  timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
  include_public_search INTEGER NOT NULL DEFAULT 1,
  include_platform_search INTEGER NOT NULL DEFAULT 1,
  platform_connectors_json TEXT NOT NULL DEFAULT '[]',
  search_base_url TEXT,
  last_run_at TEXT,
  next_run_at TEXT,
  last_status TEXT,
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS browser_pairings (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  last_seen_at TEXT,
  expires_at TEXT
);

CREATE TABLE IF NOT EXISTS browser_tasks (
  id TEXT PRIMARY KEY,
  search_plan_step_id TEXT REFERENCES search_plan_steps(id) ON DELETE SET NULL,
  platform TEXT NOT NULL,
  mode TEXT NOT NULL,
  query_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'ready',
  claimed_by TEXT,
  claimed_at TEXT,
  heartbeat_at TEXT,
  lease_expires_at TEXT,
  page_number INTEGER NOT NULL DEFAULT 0,
  discovered_count INTEGER NOT NULL DEFAULT 0,
  captured_count INTEGER NOT NULL DEFAULT 0,
  max_pages INTEGER NOT NULL DEFAULT 3,
  max_jobs INTEGER NOT NULL DEFAULT 30,
  requires_user_action INTEGER NOT NULL DEFAULT 0,
  user_action_reason TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS browser_task_events (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES browser_tasks(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  message TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS browser_captures (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES browser_tasks(id) ON DELETE CASCADE,
  platform_job_id TEXT,
  source_url TEXT NOT NULL,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
  job_post_id TEXT REFERENCES job_posts(id) ON DELETE SET NULL,
  content_hash TEXT NOT NULL,
  screenshot_path TEXT,
  captured_at TEXT NOT NULL,
  UNIQUE(task_id, source_url, content_hash)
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

CREATE TABLE IF NOT EXISTS interview_questions (
  id TEXT PRIMARY KEY,
  interview_report_id TEXT NOT NULL REFERENCES interview_reports(id) ON DELETE CASCADE,
  evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
  stage TEXT,
  raw_question TEXT NOT NULL,
  normalized_question TEXT NOT NULL,
  topic TEXT,
  question_type TEXT NOT NULL DEFAULT 'knowledge',
  created_at TEXT NOT NULL,
  UNIQUE(interview_report_id, normalized_question)
);

CREATE TABLE IF NOT EXISTS interview_search_runs (
  id TEXT PRIMARY KEY,
  target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'ready',
  found_count INTEGER NOT NULL DEFAULT 0,
  imported_count INTEGER NOT NULL DEFAULT 0,
  error_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS interview_search_queries (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES interview_search_runs(id) ON DELETE CASCADE,
  source TEXT NOT NULL,
  query TEXT NOT NULL,
  page_limit INTEGER NOT NULL DEFAULT 3,
  status TEXT NOT NULL DEFAULT 'pending',
  found_count INTEGER NOT NULL DEFAULT 0,
  browser_task_id TEXT REFERENCES browser_tasks(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL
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

CREATE TABLE IF NOT EXISTS target_practice_items (
  id TEXT PRIMARY KEY,
  target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
  source_type TEXT NOT NULL DEFAULT 'user',
  prompt TEXT NOT NULL,
  answer_outline TEXT NOT NULL DEFAULT '',
  user_answer TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  source_ref TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(target_job_id, source_type, prompt)
);

CREATE TABLE IF NOT EXISTS interview_debriefs (
  id TEXT PRIMARY KEY,
  target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
  evidence_item_id TEXT REFERENCES evidence_items(id) ON DELETE SET NULL,
  stage TEXT NOT NULL,
  happened_at TEXT,
  outcome TEXT NOT NULL DEFAULT 'pending',
  difficulty INTEGER,
  questions_json TEXT NOT NULL DEFAULT '[]',
  went_well_json TEXT NOT NULL DEFAULT '[]',
  gaps_json TEXT NOT NULL DEFAULT '[]',
  notes TEXT,
  next_action TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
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
        seed_career_site_registry(conn)
        conn.commit()
    finally:
        conn.close()


def ensure_schema_migrations(conn) -> None:
    job_columns = {row["name"] for row in conn.execute("PRAGMA table_info(job_posts)").fetchall()}
    for name in ("detail_url", "apply_url", "external_job_id", "application_status", "verified_at",
                 "verification_reason", "check_started_at", "detail_fetched_at", "personal_status", "personal_checked_at"):
        if name not in job_columns:
            default = " NOT NULL DEFAULT 'unchecked'" if name == "application_status" else ""
            conn.execute(f"ALTER TABLE job_posts ADD COLUMN {name} TEXT{default}")
    if "review_status" not in job_columns:
        conn.execute("ALTER TABLE job_posts ADD COLUMN review_status TEXT NOT NULL DEFAULT 'inbox'")
    # Older dynamic-page extraction invented fragment URLs because the listing
    # API did not expose an anchor. These two sites have stable, verified detail
    # routes; repair existing local records so users do not keep seeing a career
    # homepage after upgrading.
    legacy_url_repairs = (
        (
            "https://hr.xiaomi.com/website/opportunities.html#official-job-",
            "https://hr.xiaomi.com/job/view/",
        ),
        (
            "https://zhaopin.kuaishou.cn/#official-job-",
            "https://zhaopin.kuaishou.cn/recruit/e/#/official/social/job-info/",
        ),
    )
    for old_prefix, new_prefix in legacy_url_repairs:
        conn.execute(
            "UPDATE job_posts SET source_url=replace(source_url, ?, ?) WHERE source_url LIKE ?",
            (old_prefix, new_prefix, f"{old_prefix}%"),
        )
        conn.execute(
            "UPDATE raw_artifacts SET source_url=replace(source_url, ?, ?) WHERE source_url LIKE ?",
            (old_prefix, new_prefix, f"{old_prefix}%"),
        )
        conn.execute(
            "UPDATE evidence_items SET metadata_json=replace(metadata_json, ?, ?) WHERE metadata_json LIKE ?",
            (old_prefix, new_prefix, f"%{old_prefix}%"),
        )
    conn.execute(
        """UPDATE job_posts
           SET title=trim(substr(
               substr(description, instr(description, char(10)) + 1), 1,
               instr(substr(description, instr(description, char(10)) + 1), ' 职位 ID：') - 1
           ))
           WHERE title LIKE '公司：%'
             AND instr(description, char(10)) > 0
             AND instr(substr(description, instr(description, char(10)) + 1), ' 职位 ID：') > 1"""
    )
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
        CREATE TABLE IF NOT EXISTS job_feedback (
          id TEXT PRIMARY KEY,
          job_post_id TEXT NOT NULL REFERENCES job_posts(id) ON DELETE CASCADE,
          target_id TEXT REFERENCES job_search_targets(id) ON DELETE SET NULL,
          feedback_type TEXT NOT NULL,
          reason TEXT,
          created_at TEXT NOT NULL
        )
        """
    )
    feedback_columns = {row["name"] for row in conn.execute("PRAGMA table_info(job_feedback)").fetchall()}
    if "target_id" not in feedback_columns:
        conn.execute("ALTER TABLE job_feedback ADD COLUMN target_id TEXT REFERENCES job_search_targets(id) ON DELETE SET NULL")
    task_columns = {row["name"] for row in conn.execute("PRAGMA table_info(search_tasks)").fetchall()}
    for column, definition in (
        ("lease_owner", "TEXT"),
        ("lease_expires_at", "TEXT"),
        ("heartbeat_at", "TEXT"),
    ):
        if column not in task_columns:
            conn.execute(f"ALTER TABLE search_tasks ADD COLUMN {column} {definition}")
    plan_step_columns = {row["name"] for row in conn.execute("PRAGMA table_info(search_plan_steps)").fetchall()}
    if "step_order" not in plan_step_columns:
        conn.execute("ALTER TABLE search_plan_steps ADD COLUMN step_order INTEGER NOT NULL DEFAULT 0")
    target_columns = {row["name"] for row in conn.execute("PRAGMA table_info(job_search_targets)").fetchall()}
    for column, definition in (
        ("preference_text", "TEXT"),
        ("company_preferences_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("experiences_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("candidate_types_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("role_aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("locked_keywords_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("suggested_keywords_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("search_mode", "TEXT NOT NULL DEFAULT 'balanced'"),
    ):
        if column not in target_columns:
            conn.execute(f"ALTER TABLE job_search_targets ADD COLUMN {column} {definition}")
    company_columns = {row["name"] for row in conn.execute("PRAGMA table_info(target_companies)").fetchall()}
    for column, definition in (
        ("target_id", "TEXT REFERENCES job_search_targets(id) ON DELETE CASCADE"),
        ("fit_reason", "TEXT"),
        ("fit_score", "REAL NOT NULL DEFAULT 0"),
        ("discovery_status", "TEXT NOT NULL DEFAULT 'suggested'"),
        ("career_access", "TEXT NOT NULL DEFAULT 'unknown'"),
        ("career_url_source", "TEXT NOT NULL DEFAULT 'unknown'"),
        ("last_error", "TEXT"),
    ):
        if column not in company_columns:
            conn.execute(f"ALTER TABLE target_companies ADD COLUMN {column} {definition}")
    registry_columns = {row["name"] for row in conn.execute("PRAGMA table_info(career_site_registry)").fetchall()}
    for column, definition in (
        ("country_code", "TEXT NOT NULL DEFAULT 'CN'"),
        ("source_name", "TEXT"),
        ("source_url", "TEXT"),
    ):
        if column not in registry_columns:
            conn.execute(f"ALTER TABLE career_site_registry ADD COLUMN {column} {definition}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_career_site_registry_status ON career_site_registry(status, country_code)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_search_runs (
          id TEXT PRIMARY KEY,
          target_id TEXT NOT NULL REFERENCES job_search_targets(id) ON DELETE CASCADE,
          plan_id TEXT NOT NULL REFERENCES search_plans(id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'created',
          summary TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL,
          started_at TEXT,
          finished_at TEXT
        )
        """
    )
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS automation_policies (
          id TEXT PRIMARY KEY,
          target_id TEXT NOT NULL UNIQUE REFERENCES job_search_targets(id) ON DELETE CASCADE,
          enabled INTEGER NOT NULL DEFAULT 0,
          run_time_local TEXT NOT NULL DEFAULT '09:00',
          timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
          include_public_search INTEGER NOT NULL DEFAULT 1,
          include_platform_search INTEGER NOT NULL DEFAULT 1,
          platform_connectors_json TEXT NOT NULL DEFAULT '[]',
          search_base_url TEXT,
          last_run_at TEXT,
          next_run_at TEXT,
          last_status TEXT,
          last_error TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS target_practice_items (
          id TEXT PRIMARY KEY,
          target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
          source_type TEXT NOT NULL DEFAULT 'user',
          prompt TEXT NOT NULL,
          answer_outline TEXT NOT NULL DEFAULT '',
          user_answer TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'todo',
          source_ref TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE(target_job_id, source_type, prompt)
        );
        CREATE TABLE IF NOT EXISTS interview_debriefs (
          id TEXT PRIMARY KEY,
          target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
          evidence_item_id TEXT REFERENCES evidence_items(id) ON DELETE SET NULL,
          stage TEXT NOT NULL,
          happened_at TEXT,
          outcome TEXT NOT NULL DEFAULT 'pending',
          difficulty INTEGER,
          questions_json TEXT NOT NULL DEFAULT '[]',
          went_well_json TEXT NOT NULL DEFAULT '[]',
          gaps_json TEXT NOT NULL DEFAULT '[]',
          notes TEXT,
          next_action TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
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
    # Target-job workspace tables are repeated here so upgrades from older local
    # databases receive them even when the initial schema predates this release.
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS target_jobs (
          id TEXT PRIMARY KEY,
          job_post_id TEXT NOT NULL UNIQUE REFERENCES job_posts(id) ON DELETE CASCADE,
          resume_id TEXT REFERENCES resumes(id) ON DELETE SET NULL,
          status TEXT NOT NULL DEFAULT 'considering',
          priority INTEGER NOT NULL DEFAULT 0,
          notes TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS interview_questions (
          id TEXT PRIMARY KEY,
          interview_report_id TEXT NOT NULL REFERENCES interview_reports(id) ON DELETE CASCADE,
          evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
          stage TEXT,
          raw_question TEXT NOT NULL,
          normalized_question TEXT NOT NULL,
          topic TEXT,
          question_type TEXT NOT NULL DEFAULT 'knowledge',
          created_at TEXT NOT NULL,
          UNIQUE(interview_report_id, normalized_question)
        );
        CREATE TABLE IF NOT EXISTS target_job_evidence (
          target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
          evidence_item_id TEXT NOT NULL REFERENCES evidence_items(id) ON DELETE CASCADE,
          interview_report_id TEXT REFERENCES interview_reports(id) ON DELETE SET NULL,
          relevance_tier TEXT NOT NULL DEFAULT 'general',
          relevance_score REAL NOT NULL DEFAULT 0,
          match_reasons_json TEXT NOT NULL DEFAULT '[]',
          created_at TEXT NOT NULL,
          PRIMARY KEY (target_job_id, evidence_item_id)
        );
        CREATE TABLE IF NOT EXISTS interview_search_runs (
          id TEXT PRIMARY KEY,
          target_job_id TEXT NOT NULL REFERENCES target_jobs(id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'ready',
          found_count INTEGER NOT NULL DEFAULT 0,
          imported_count INTEGER NOT NULL DEFAULT 0,
          error_count INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,
          started_at TEXT,
          finished_at TEXT
        );
        CREATE TABLE IF NOT EXISTS interview_search_queries (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL REFERENCES interview_search_runs(id) ON DELETE CASCADE,
          source TEXT NOT NULL,
          query TEXT NOT NULL,
          page_limit INTEGER NOT NULL DEFAULT 3,
          status TEXT NOT NULL DEFAULT 'pending',
          found_count INTEGER NOT NULL DEFAULT 0,
          browser_task_id TEXT REFERENCES browser_tasks(id) ON DELETE SET NULL,
          created_at TEXT NOT NULL
        );
        """
    )
