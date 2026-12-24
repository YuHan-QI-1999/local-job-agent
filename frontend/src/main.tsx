import ApplicationLinks, { ApplicationLinkData } from "./components/ApplicationLinks";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { AppShell, type AppView } from "./components/AppShell";
import { DashboardPage } from "./pages/DashboardPage";
import { TargetJobsPage } from "./pages/TargetJobsPage";
import { JobDiscoveryPage } from "./pages/JobDiscoveryPage";
import { DirectionsPage } from "./pages/DirectionsPage";

const API_BASE = (import.meta as any).env?.VITE_API_BASE ?? "http://127.0.0.1:8000/api";

type EvidenceItem = {
  id: string;
  artifact_id: string;
  item_type: string;
  title: string;
  body_text: string;
  source_url?: string | null;
  snapshot_path?: string | null;
  content_hash: string;
  credibility_base: number;
  credibility_user?: number | null;
  credibility_effective: number;
  created_at: string;
};

type StructuredEvidenceImportResponse = {
  imported_count: number;
  parsed_job_count: number;
  skipped_count: number;
  items: EvidenceItem[];
  errors: string[];
};

type JobPost = ApplicationLinkData & {
  id: string;
  evidence_item_id: string;
  title: string;
  company_name_raw?: string | null;
  city?: string | null;
  salary_text?: string | null;
  education?: string | null;
  experience?: string | null;
  description: string;
  duties: string[];
  requirements: string[];
  nice_to_have: string[];
  skills: string[];
  source_url?: string | null;
  posted_at?: string | null;
  status: string;
  review_status: string;
  first_seen_at?: string | null;
  last_seen_at?: string | null;
};

type JobPostVersion = {
  id: string;
  job_post_id: string;
  evidence_item_id: string;
  content_hash: string;
  title: string;
  snapshot: { skills?: string[]; salary_text?: string | null; city?: string | null };
  observed_at: string;
};

type Resume = {
  id: string;
  name: string;
  raw_text: string;
  profile: {
    skills?: string[]; education?: string[]; summary?: string; analysis_summary?: string;
    experience_highlights?: string[]; direction_candidates?: string[];
    experience_groups?: ResumeExperienceGroup[];
    ai_enhanced?: boolean; analysis_reason?: string | null;
  };
  facts: ResumeFact[];
  target_direction?: string | null;
  created_at: string;
  updated_at: string;
};

type ResumeExperienceGroup = { title: string; kind: string; period?: string | null; highlights: string[] };

type ResumeAnalysis = {
  resume: Resume;
  summary: string;
  skills: string[];
  education: string[];
  experience_highlights: string[];
  experience_groups: ResumeExperienceGroup[];
  direction_candidates: string[];
  ai_enhanced: boolean;
  analysis_reason?: string | null;
};

type ResumeFact = {
  id: string;
  resume_id: string;
  fact_type: string;
  value: string;
  status: string;
  source?: string | null;
  note?: string | null;
  created_at: string;
  updated_at: string;
};

type ResumeVersion = {
  id: string;
  resume_id: string;
  artifact_id?: string | null;
  version_type: string;
  summary: string;
  raw_text_hash: string;
  profile: Record<string, unknown>;
  facts: Record<string, unknown>[];
  created_at: string;
};

type ResumeVersionDiff = {
  resume_id: string;
  from_version_id: string;
  to_version_id: string;
  from_summary: string;
  to_summary: string;
  profile_changes: { field: string; before?: unknown; after?: unknown }[];
  fact_changes: { change_type: string; fact_type: string; value: string; before?: Record<string, unknown> | null; after?: Record<string, unknown> | null }[];
  fact_change_counts: Record<string, number>;
};

type MemoryItem = {
  id: string;
  memory_type: string;
  key: string;
  value: string;
  status: string;
  source?: string | null;
  note?: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
};

type MatchReport = {
  id: string;
  total_score: number;
  category_scores: Record<string, number>;
  hard_gaps: string[];
  skill_gaps: string[];
  evidence_gaps: string[];
  interview_risks: string[];
  matched_evidence: string[];
  recommendations: string[];
};

type ConnectorInfo = {
  name: string;
  source_type: string;
  risk_level: string;
  available: boolean;
  details?: string | null;
  requirements: string[];
};

type CredibilityProfile = {
  id: string;
  name: string;
  weights: Record<string, Record<string, number>>;
};

type ModelSettings = {
  id: string;
  provider: string;
  base_url: string;
  model: string;
  embedding_model: string;
  local_only: boolean;
  allow_remote_resume: boolean;
  allow_remote_evidence: boolean;
  api_key_configured: boolean;
  api_key_masked?: string | null;
  secret_storage: "none" | "system_keyring" | "protected_local_file";
  created_at: string;
  updated_at: string;
};

type ProviderPreset = {
  id: string;
  name: string;
  region: "mainland" | "global" | "local" | "custom";
  api_format: string;
  base_url: string;
  default_model: string;
  requires_api_key: boolean;
  description: string;
  console_url?: string | null;
};

type ModelConnectionTest = {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  message: string;
};

type SearchResult = {
  answer: string;
  retriever: string;
  low_confidence: boolean;
  citations: {
    chunk_id: string;
    evidence_item_id: string;
    title: string;
    source_url?: string | null;
    snapshot_path?: string | null;
    score: number;
    credibility: number;
  }[];
};

type RagStatus = {
  settings: {
    id: string;
    retriever: "lexical" | "hybrid" | "vector";
    vector_store: "none" | "sqlite" | "qdrant" | "chroma";
    embedding_provider: "none" | "local_hash" | "ollama" | "openai_compatible" | "lmstudio";
    embedding_model?: string | null;
    top_k: number;
    min_score: number;
    created_at: string;
    updated_at: string;
  };
  index: {
    id: string;
    retriever: string;
    vector_store: string;
    embedding_model?: string | null;
    chunk_count: number;
    status: string;
    last_built_at?: string | null;
    metadata: Record<string, unknown>;
    updated_at: string;
  };
};

type SearchTask = {
  id: string;
  name: string;
  query: { urls?: string[]; parse_as_job?: boolean };
  connector_ids: string[];
  status: string;
  found_count: number;
  imported_count: number;
  parsed_job_count: number;
  errors: string[];
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  items?: {
    id: string;
    source_url?: string | null;
    status: string;
    evidence_item_id?: string | null;
    job_post_id?: string | null;
    error?: string | null;
  }[];
};

type TaskRecoveryResponse = {
  scheduled_count: number;
  items: {
    task_id: string;
    name: string;
    status: string;
    connector_ids: string[];
    unfinished_count: number;
  }[];
};

type InterviewReport = {
  id: string;
  evidence_item_id: string;
  company?: string | null;
  role?: string | null;
  stages: string[];
  topics: string[];
  questions: string[];
  confidence_score: number;
  generated_at: string;
};

type PreparationReport = {
  id: string;
  resume_id: string;
  job_post_id: string;
  match_report_id?: string | null;
  focus_topics: string[];
  risk_items: string[];
  action_items: string[];
  citations: {
    evidence_item_id: string;
    report_id?: string | null;
    title: string;
    source_url?: string | null;
    credibility: number;
  }[];
  scope?: Record<string, unknown>;
  confidence_score: number;
  generated_at: string;
};

type TargetJob = {
  id: string;
  job_post_id: string;
  resume_id?: string | null;
  status: string;
  priority: number;
  notes?: string | null;
  created_at: string;
  updated_at: string;
  job: JobPost;
  resume?: { id: string; name: string } | null;
  match_score?: number | null;
  interview_count: number;
  preparation_count: number;
  application_status?: string | null;
};

type TargetWorkspace = {
  target_job: TargetJob;
  latest_match?: MatchReport | null;
  interview_intelligence: {
    evidence_count: number;
    sources: Record<string, number>;
    stages: [string, number][];
    topics: [string, number][];
    questions: { normalized_question: string; raw_question: string; topic?: string | null; stage?: string | null; sample_count: number }[];
    items: { evidence_item_id: string; title: string; source_url?: string | null; published_at?: string | null; relevance_tier: string; relevance_score: number; match_reasons: string[] }[];
    latest_search_run?: { status: string; queries: { query: string; status: string; found_count: number }[]; browser_task_ids: string[] } | null;
  };
  latest_preparation?: PreparationReport | null;
  application?: { status?: string } | null;
  next_action: { kind: string; title: string; view: string };
  readiness: { level: string; completed_steps: number; total_steps: number; checks: { id: string; label: string; done: boolean }[]; gaps: string[]; application_started: boolean };
  brief: { headline: string; fit_level: string; strengths: string[]; risks: string[]; focus_topics: string[]; sample_questions: string[]; source_count: number };
  practice_summary: { total: number; todo: number; practicing: number; ready: number; latest_debrief_at?: string | null };
};

type ApplicationMaterials = {
  job?: { id: string; title: string; company?: string | null; skills?: string[] };
  resume?: { id: string; name: string } | null;
  confirmed_facts?: ResumeFact[];
  denied_facts?: ResumeFact[];
  skill_gaps?: string[];
  evidence_gaps?: string[];
  do_not_claim?: string[];
  user_memory?: MemoryItem[];
  checklist?: string[];
  source_url?: string | null;
  generated_at?: string;
};

type ApplicationRecord = {
  id: string;
  job_post_id: string;
  resume_id?: string | null;
  status: string;
  source_url?: string | null;
  notes?: string | null;
  materials: ApplicationMaterials | Record<string, never>;
  created_at: string;
  updated_at: string;
};

type ApplicationEventRecord = {
  id: string;
  application_id: string;
  event_type: string;
  status: string;
  title: string;
  note?: string | null;
  due_at?: string | null;
  source_url?: string | null;
  created_at: string;
  updated_at: string;
};

type ResumeExportRecord = {
  id: string;
  application_id: string;
  resume_id: string;
  job_post_id: string;
  format: string;
  content_path: string;
  content_text: string;
  guardrails: Record<string, unknown>;
  created_at: string;
};

type ResumeOptimizationRecord = {
  id: string;
  application_id: string;
  resume_id: string;
  job_post_id: string;
  direct_edits: { section: string; action: string; text: string; reason: string; source_fact_id?: string | null }[];
  needs_confirmation: { section: string; action: string; text: string; reason: string }[];
  forbidden_claims: { section: string; action: string; text: string; reason: string }[];
  guardrails: Record<string, unknown>;
  created_at: string;
};

type ResumeOptimizationApplyResult = {
  optimization_id: string;
  resume_id: string;
  applied_facts: ResumeFact[];
  skipped: Record<string, unknown>[];
  guardrails: Record<string, unknown>;
};

type BrowserAssistRecord = {
  application_id: string;
  source_url?: string | null;
  manual_steps: string[];
  prefill_notes: string;
  safety_guardrails: string[];
  event_ids: string[];
};

type JobSearchTarget = {
  id: string; name: string; preference_text?: string | null; company_preferences: string[]; roles: string[]; cities: string[]; salary_min_k?: number | null;
  salary_max_k?: number | null; experience?: string | null; experiences: string[]; education?: string | null;
  candidate_type?: string | null; candidate_types: string[]; job_type?: string | null; include_keywords: string[];
  industries: string[]; company_sizes: string[]; work_modes: string[];
  exclude_keywords: string[]; role_aliases: string[]; locked_keywords: string[];
  suggested_keywords: string[]; search_mode: "strict" | "balanced" | "explore"; enabled: boolean;
};

type SearchIntent = {
  summary: string; roles: string[]; cities: string[]; company_sizes: string[];
  experience?: string | null; experiences: string[]; candidate_type?: string | null; candidate_types: string[]; job_type?: string | null;
  industries: string[]; include_keywords: string[]; exclude_keywords: string[];
  ai_enhanced: boolean; analysis_reason?: string | null;
};

type DirectionSuggestion = {
  value: string; kind: "role" | "keyword"; source: "resume" | "market" | "existing_target";
  reason: string; confidence: number;
};

type JobRecommendation = {
  job: JobPost; direction_id: string; direction_name: string;
  relevance_level: "strong" | "possible" | "weak" | "conflict";
  priority_rank: number; priority_label: string;
  reasons: string[]; conflicts: string[]; feedback_effects: string[];
  freshness: { status: string; label: string; days_old?: number | null };
  duplicate: { possible: boolean; related_job_ids: string[]; reason?: string | null };
};
type RecommendationSummary = { current_count?: number; qualified_count?: number; status_counts?: Record<string, number>; empty_reason?: string | null; stale_items?: JobRecommendation[]; direction_matched_count: number; exclusion_counts: Record<string, number> };

type SearchTermPreview = { target_id: string; search_mode: string; core_roles: string[]; accepted_aliases: string[]; keywords: string[]; exclude_keywords: string[]; platform_queries: string[]; public_queries: string[]; queries: string[] };

type DailySearchRun = { id: string; target_id: string; plan_id: string; status: string; summary: string; created_at: string; started_at?: string | null; finished_at?: string | null };
type ActionInboxItem = { id: string; kind: string; title: string; detail: string; action_label: string; action_view: string; related_id?: string | null; priority: number };
type AutomationPolicy = {
  id: string; target_id: string; enabled: boolean; run_time_local: string; timezone: string;
  include_public_search: boolean; include_platform_search: boolean; platform_connectors: string[];
  search_base_url?: string | null; last_run_at?: string | null; next_run_at?: string | null;
  last_status?: string | null; last_error?: string | null;
};
type PracticeItem = {
  id: string; target_job_id: string; source_type: string; prompt: string; answer_outline: string;
  user_answer: string; status: "todo" | "practicing" | "ready"; source_ref?: string | null;
  created_at: string; updated_at: string;
};
type InterviewDebrief = {
  id: string; target_job_id: string; stage: string; happened_at?: string | null;
  outcome: "pending" | "passed" | "rejected" | "unknown"; difficulty?: number | null;
  questions: string[]; went_well: string[]; gaps: string[]; notes?: string | null;
  next_action?: string | null; created_at: string; updated_at: string;
};

type TargetCompany = {
  id: string; target_id?: string | null; name: string; aliases: string[]; official_url?: string | null;
  career_url?: string | null; target_keywords: string[]; enabled: boolean;
  fit_reason?: string | null; fit_score: number; discovery_status: string;
  stored_job_count: number;
  career_access: "public" | "login_required" | "mixed" | "unknown";
  career_url_source: string; last_error?: string | null;
};

type CompanyDiscovery = {
  target_id: string; companies: TargetCompany[]; plan_id?: string | null;
  ai_enhanced: boolean; analysis_reason?: string | null;
};

type SearchPlanStep = {
  id: string; connector_id: string; mode: string; label: string; status: string;
  task_id?: string | null; requires_user_action: boolean; user_action_reason?: string | null;
  result_count: number; error?: string | null;
};

type SearchPlan = {
  id: string; target_id: string; name: string; status: string; estimated_pages: number;
  steps: SearchPlanStep[];
};

type BrowserPairing = { pairing_id: string; token: string; expires_at?: string | null; server_url: string };
type BrowserPairingStatus = {
  state: "not_configured" | "waiting_verification" | "connected";
  pairing_id?: string | null; name?: string | null; created_at?: string | null;
  last_seen_at?: string | null; expires_at?: string | null;
};

type BrowserTask = {
  id: string; platform: string; mode: string; status: string; page_number: number;
  discovered_count: number; captured_count: number; max_pages: number; max_jobs: number;
  requires_user_action: boolean; user_action_reason?: string | null; error?: string | null;
  query?: Record<string, unknown>;
};

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: { ...(isFormData ? {} : { "Content-Type": "application/json" }), ...(init?.headers ?? {}) },
      ...init,
    });
  } catch (cause) {
    const detail = cause instanceof Error ? cause.message : String(cause);
    throw new Error(`无法连接本地后端（${detail}）。请确认后端仍在运行后重试。`);
  }
  if (!res.ok) {
    throw new Error(await res.text());
  }
  return res.json();
}

function withParams(path: string, params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && String(value).trim() !== "") {
      search.set(key, String(value));
    }
  });
  const query = search.toString();
  return query ? `${path}?${query}` : path;
}

function searchJobLibrary(query: string, city: string, ignored: boolean, offset: number, limit: number, status: string, targetId?: string) {
  return api<{ items: JobPost[]; has_more: boolean }>(withParams("/jobs", {
    q: query, city, target_id: targetId, application_status: status, review_status: ignored ? "ignored" : status ? "inbox" : "", sort: "relevance", offset, limit,
  }));
}

const connectorCopy: Record<string, { label: string; description: string; fix?: string }> = {
  manual_text: { label: "粘贴文本", description: "直接保存岗位描述、面经或个人笔记。" },
  url: { label: "普通网页", description: "从你提供的公开网页提取正文。" },
  article_url: { label: "文章页面", description: "保存公开文章并保留原始链接。" },
  job_board_url: { label: "岗位详情页", description: "从公开岗位链接提取职位信息。" },
  job_board_search: { label: "公开岗位列表", description: "从公开搜索页发现多个岗位。" },
  interview_source_url: { label: "面经页面", description: "从公开面经中整理流程、题目和关注点。" },
  company_career: { label: "公司招聘官网", description: "沿公司官网的招聘入口发现岗位。" },
  web_job_search: { label: "公开网页搜索", description: "通过你配置的搜索服务寻找岗位线索。" },
  boss_browser: { label: "BOSS 直聘", description: "通过浏览器扩展读取你已登录的搜索页面。" },
  liepin_browser: { label: "猎聘", description: "通过浏览器扩展读取你已登录的搜索页面。" },
  zhaopin_browser: { label: "智联招聘", description: "通过浏览器扩展读取你已登录的搜索页面。" },
  text_file: { label: "文本文件", description: "导入 TXT、Markdown 等文本资料。" },
  pdf_file: { label: "PDF 文件", description: "提取文本型 PDF 中的内容。", fix: "安装 PDF 解析组件后即可使用。" },
  image_ocr: { label: "图片文字识别", description: "识别截图或扫描图片里的文字。", fix: "安装图片识别组件和本机 OCR 后即可使用。" },
};

const connectorGroups = [
  { title: "寻找岗位", note: "从公开网页或已登录的招聘平台发现岗位。", names: ["company_career", "web_job_search", "job_board_search", "boss_browser", "liepin_browser", "zhaopin_browser"] },
  { title: "导入网页", note: "把岗位详情、文章和面经保存到本地资料库。", names: ["url", "article_url", "job_board_url", "interview_source_url"] },
  { title: "导入文件", note: "处理粘贴内容和本机文件。", names: ["manual_text", "text_file", "pdf_file", "image_ocr"] },
];

const sourceTypeLabels: Record<string, string> = {
  manual_text: "手动录入",
  url: "普通网页",
  article_url: "公开文章",
  job_board_url: "岗位详情页",
  job_board_search: "岗位搜索页",
  interview_source_url: "面经页面",
  company_career: "公司招聘官网",
  web_job_search: "公开网页搜索",
  boss_browser: "BOSS 直聘页面",
  liepin_browser: "猎聘页面",
  zhaopin_browser: "智联招聘页面",
  text_file: "文本文件",
  pdf_file: "PDF 文件",
  image_ocr: "图片文字识别",
  official_site: "企业或机构官网",
  job_board: "招聘平台",
  user_upload: "用户上传文件",
  forum_interview: "社区面经",
  social_media: "社交媒体",
  ai_inference: "AI 生成内容",
};

function App() {
  const initialHash = window.location.hash.replace("#", "") as AppView;
  const [activeView, setActiveView] = useState<AppView>(["home", "search", "directions", "targets", "resume", "prepare", "apply", "library", "settings"].includes(initialHash) ? initialHash : "home");
  const [searchMode, setSearchMode] = useState<"agent" | "browser" | "import">("agent");
  const [settingsMode, setSettingsMode] = useState<"ai" | "capabilities" | "retrieval">("ai");
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [jobs, setJobs] = useState<JobPost[]>([]);
  const [jobVersions, setJobVersions] = useState<Record<string, JobPostVersion[]>>({});
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [resumeVersions, setResumeVersions] = useState<ResumeVersion[]>([]);
  const [resumeVersionDiff, setResumeVersionDiff] = useState<ResumeVersionDiff | null>(null);
  const [resumeAnalysis, setResumeAnalysis] = useState<ResumeAnalysis | null>(null);
  const [resumeImportBusy, setResumeImportBusy] = useState(false);
  const [resumeDeleteBusy, setResumeDeleteBusy] = useState(false);
  const [resumeSavedNotice, setResumeSavedNotice] = useState("");
  const [selectedResume, setSelectedResume] = useState("");
  const [selectedJob, setSelectedJob] = useState("");
  const [report, setReport] = useState<MatchReport | null>(null);
  const [connectors, setConnectors] = useState<ConnectorInfo[]>([]);
  const [credibility, setCredibility] = useState<CredibilityProfile | null>(null);
  const [modelSettings, setModelSettings] = useState<ModelSettings | null>(null);
  const [modelSettingsDraft, setModelSettingsDraft] = useState<ModelSettings | null>(null);
  const [providerPresets, setProviderPresets] = useState<ProviderPreset[]>([]);
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const [modelConnectionTest, setModelConnectionTest] = useState<ModelConnectionTest | null>(null);
  const [ragStatus, setRagStatus] = useState<RagStatus | null>(null);
  const [ragSettingsDraft, setRagSettingsDraft] = useState<RagStatus["settings"] | null>(null);
  const [memoryItems, setMemoryItems] = useState<MemoryItem[]>([]);
  const [sourceTypeWeights, setSourceTypeWeights] = useState<Record<string, number>>({});
  const [interviewsOnly, setInterviewsOnly] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResult, setSearchResult] = useState<SearchResult | null>(null);
  const [evidenceFilter, setEvidenceFilter] = useState({ q: "", item_type: "", source_type: "", min_credibility: "", sort: "created_desc" });
  const [jobFilter, setJobFilter] = useState({ q: "", company: "", city: "", skill: "", sort: "first_seen_desc" });
  const [tasks, setTasks] = useState<SearchTask[]>([]);
  const [searchTargets, setSearchTargets] = useState<JobSearchTarget[]>([]);
  const activeDirectionRef = useRef("");
  const [activeDirectionId, setActiveDirectionId] = useState("");
  const [directionSuggestions, setDirectionSuggestions] = useState<DirectionSuggestion[]>([]);
  const [searchTermPreview, setSearchTermPreview] = useState<SearchTermPreview | null>(null);
  const [recommendations, setRecommendations] = useState<JobRecommendation[]>([]);
  const [recommendationSummary, setRecommendationSummary] = useState<RecommendationSummary>({ direction_matched_count: 0, exclusion_counts: {} });
  const [learnedFeedbackCount, setLearnedFeedbackCount] = useState(0);
  const [directionBusy, setDirectionBusy] = useState("");
  const [dailyRuns, setDailyRuns] = useState<DailySearchRun[]>([]);
  const [actionInbox, setActionInbox] = useState<ActionInboxItem[]>([]);
  const [automationPolicies, setAutomationPolicies] = useState<AutomationPolicy[]>([]);
  const [dailyRunBusy, setDailyRunBusy] = useState(false);
  const [companyDiscoveryBusy, setCompanyDiscoveryBusy] = useState(false);
  const [jobsClearing, setJobsClearing] = useState(false);
  const [operationalRefreshedAt, setOperationalRefreshedAt] = useState(Date.now());
  const [targetCompanies, setTargetCompanies] = useState<TargetCompany[]>([]);
  const [searchPlans, setSearchPlans] = useState<SearchPlan[]>([]);
  const [browserTasks, setBrowserTasks] = useState<BrowserTask[]>([]);
  const [browserPairing, setBrowserPairing] = useState<BrowserPairing | null>(null);
  const [browserPairingStatus, setBrowserPairingStatus] = useState<BrowserPairingStatus>({ state: "not_configured" });
  const [targetJobs, setTargetJobs] = useState<TargetJob[]>([]);
  const [activeTargetId, setActiveTargetId] = useState("");
  const [targetWorkspace, setTargetWorkspace] = useState<TargetWorkspace | null>(null);
  const [targetTab, setTargetTab] = useState("overview");
  const [targetBusy, setTargetBusy] = useState("");
  const [practiceItems, setPracticeItems] = useState<PracticeItem[]>([]);
  const [interviewDebriefs, setInterviewDebriefs] = useState<InterviewDebrief[]>([]);
  const [selectedTask, setSelectedTask] = useState<SearchTask | null>(null);
  const [interviewReports, setInterviewReports] = useState<InterviewReport[]>([]);
  const [preparationReports, setPreparationReports] = useState<PreparationReport[]>([]);
  const [prepReport, setPrepReport] = useState<PreparationReport | null>(null);
  const [prepScope, setPrepScope] = useState("strict");
  const [applications, setApplications] = useState<ApplicationRecord[]>([]);
  const [selectedApplication, setSelectedApplication] = useState<ApplicationRecord | null>(null);
  const [applicationEvents, setApplicationEvents] = useState<ApplicationEventRecord[]>([]);
  const [resumeExport, setResumeExport] = useState<ResumeExportRecord | null>(null);
  const [resumeOptimization, setResumeOptimization] = useState<ResumeOptimizationRecord | null>(null);
  const [browserAssist, setBrowserAssist] = useState<BrowserAssistRecord | null>(null);
  const [applicationStatus, setApplicationStatus] = useState("draft");
  const [applicationNotes, setApplicationNotes] = useState("");
  const [eventType, setEventType] = useState("deadline");
  const [eventTitle, setEventTitle] = useState("");
  const [eventDueAt, setEventDueAt] = useState("");
  const [eventNote, setEventNote] = useState("");
  const [credibilityDrafts, setCredibilityDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState("");

  const [evidenceTitle, setEvidenceTitle] = useState("Backend JD");
  const [sourceUrl, setSourceUrl] = useState("");
  const [urlToImport, setUrlToImport] = useState("");
  const [fileToImport, setFileToImport] = useState<File | null>(null);
  const [evidenceItemType, setEvidenceItemType] = useState("job_post");
  const [taskName, setTaskName] = useState("Job URL batch import");
  const [taskSourceMode, setTaskSourceMode] = useState("url");
  const [taskUrls, setTaskUrls] = useState("");
  const [careerTaskName, setCareerTaskName] = useState("Company career discovery");
  const [careerStartUrls, setCareerStartUrls] = useState("");
  const [careerKeywords, setCareerKeywords] = useState("job,career,backend,engineer");
  const [careerMaxPages, setCareerMaxPages] = useState(20);
  const [careerRateLimit, setCareerRateLimit] = useState(1);
  const [jobBoardSearchTaskName, setJobBoardSearchTaskName] = useState("Job board public listing search");
  const [jobBoardSearchUrls, setJobBoardSearchUrls] = useState("");
  const [jobBoardSearchKeywords, setJobBoardSearchKeywords] = useState("backend,engineer,job");
  const [jobBoardSearchMaxResults, setJobBoardSearchMaxResults] = useState(20);
  const [jobBoardSearchRateLimit, setJobBoardSearchRateLimit] = useState(1);
  const [evidenceText, setEvidenceText] = useState("");
  const [resumeName, setResumeName] = useState("My Resume");
  const [resumeText, setResumeText] = useState("");
  const [factType, setFactType] = useState("skill");
  const [factValue, setFactValue] = useState("");
  const [factStatus, setFactStatus] = useState("confirmed");
  const [factNote, setFactNote] = useState("");
  const [memoryType, setMemoryType] = useState("preference");
  const [memoryKey, setMemoryKey] = useState("");
  const [memoryValue, setMemoryValue] = useState("");
  const [memoryNote, setMemoryNote] = useState("");
  const [targetName, setTargetName] = useState("");
  const [targetPreferenceText, setTargetPreferenceText] = useState("");
  const [targetCompanyPreferences, setTargetCompanyPreferences] = useState("");
  const [directionIntent, setDirectionIntent] = useState<SearchIntent | null>(null);
  const [targetRoles, setTargetRoles] = useState("");
  const [targetCities, setTargetCities] = useState("");
  const [targetExclude, setTargetExclude] = useState("");
  const [targetInclude, setTargetInclude] = useState("");
  const [targetRoleAliases, setTargetRoleAliases] = useState("");
  const [targetLocked, setTargetLocked] = useState("");
  const [targetSuggested, setTargetSuggested] = useState("");
  const [targetSearchMode, setTargetSearchMode] = useState<"strict" | "balanced" | "explore">("balanced");
  const [targetSalaryMin, setTargetSalaryMin] = useState("");
  const [targetSalaryMax, setTargetSalaryMax] = useState("");
  const [targetExperience, setTargetExperience] = useState("");
  const [targetEducation, setTargetEducation] = useState("");
  const [targetIndustries, setTargetIndustries] = useState("");
  const [targetCompanySizes, setTargetCompanySizes] = useState("");
  const [targetWorkModes, setTargetWorkModes] = useState("");
  const [targetCandidateType, setTargetCandidateType] = useState("社招");
  const [targetJobType, setTargetJobType] = useState("全职");
  const [companyName, setCompanyName] = useState("");
  const [companyOfficialUrl, setCompanyOfficialUrl] = useState("");
  const [companyCareerUrl, setCompanyCareerUrl] = useState("");
  const [searchBaseUrl, setSearchBaseUrl] = useState("http://127.0.0.1:8080");
  const [platformMode, setPlatformMode] = useState("");
  const [platformConnector, setPlatformConnector] = useState("boss_browser");
  const [platformSearchUrl, setPlatformSearchUrl] = useState("");

  async function checkApplicationLink(jobId: string, report: boolean, deferRefresh = false) {
    const path = "/jobs/" + encodeURIComponent(jobId);
    const action = report ? "/report-broken" : "/verify-application?force=true";
    let result = await api<JobPost>(path + action, { method: "POST" });
    for (let i = 0; result.application_status === "checking" && i < 90; i++) {
      await new Promise(resolve => window.setTimeout(resolve, 1500));
      result = await api<JobPost>(path);
    }
    if (!deferRefresh) await refresh();
    return result;
  }

  async function confirmLink(jobId: string, status: string | null) {
    await api<JobPost>("/jobs/" + encodeURIComponent(jobId) + "/personal-confirmation", {
      method: "PUT", body: JSON.stringify({ status }),
    });
    await refresh();
  }

  async function refresh(directionOverride?: string) {
    const requestedDirection = activeDirectionRef.current;
    const [e, j, r, c, cp, ms, providers, rag, t, ir, pr, ar, mem, targets, companies, plans, browser, targetItems, runs, inbox, policies, pairingStatus] = await Promise.all([
      api<{ items: EvidenceItem[] }>(withParams("/evidence", evidenceFilter)),
      api<{ items: JobPost[] }>(withParams("/jobs", jobFilter)),
      api<{ items: Resume[] }>("/resumes"),
      api<{ items: ConnectorInfo[] }>("/connectors"),
      api<CredibilityProfile>("/credibility/default"),
      api<ModelSettings>("/settings/model"),
      api<ProviderPreset[]>("/settings/model/providers"),
      api<RagStatus>("/rag/status"),
      api<{ items: SearchTask[] }>("/tasks"),
      api<{ items: InterviewReport[] }>("/interview"),
      api<{ items: PreparationReport[] }>("/preparation"),
      api<{ items: ApplicationRecord[] }>("/applications"),
      api<{ items: MemoryItem[] }>("/memory"),
      api<JobSearchTarget[]>("/search-agent/targets"),
      api<TargetCompany[]>("/search-agent/companies"),
      api<SearchPlan[]>("/search-agent/plans"),
      api<{ items: BrowserTask[] }>("/browser/tasks"),
      api<{ items: TargetJob[] }>("/target-jobs"),
      api<DailySearchRun[]>("/search-agent/daily-runs"),
      api<ActionInboxItem[]>("/search-agent/action-inbox"),
      api<AutomationPolicy[]>("/automation/policies"),
      api<BrowserPairingStatus>("/browser/pairings/status"),
    ]);
    setEvidence(e.items);
    setCredibilityDrafts(Object.fromEntries(e.items.map((item) => [item.id, item.credibility_user == null ? "" : String(item.credibility_user)])));
    setJobs(j.items);
    setResumes(r.items);
    if (selectedResume && !r.items.some((resume) => resume.id === selectedResume)) {
      setSelectedResume(r.items[0]?.id ?? "");
    }
    setConnectors(c.items);
    setCredibility(cp);
    const normalizedModelSettings = ms.provider === "openai_compatible" ? { ...ms, provider: "custom_openai" } : ms;
    setModelSettings(normalizedModelSettings);
    setModelSettingsDraft(normalizedModelSettings);
    setProviderPresets(providers);
    setRagStatus(rag);
    setRagSettingsDraft(rag.settings);
    setSourceTypeWeights(cp.weights.source_type ?? {});
    setTasks(t.items);
    setInterviewReports(ir.items);
    setPreparationReports(pr.items);
    setApplications(ar.items);
    setMemoryItems(mem.items);
    setSearchTargets(targets);
    setTargetCompanies(companies);
    setSearchPlans(plans);
    setBrowserTasks(browser.items);
    setTargetJobs(targetItems.items);
    setDailyRuns(runs);
    setActionInbox(inbox);
    setAutomationPolicies(policies);
    setBrowserPairingStatus(pairingStatus);
    if (!activeDirectionRef.current && !directionOverride && targets[0]) {
      const first = targets[0];
      setActiveDirectionId(first.id);
      applyDirectionDraft(first);
    }
    const directionId = directionOverride || activeDirectionRef.current || activeDirectionId || targets[0]?.id;
    if (requestedDirection !== activeDirectionRef.current && directionOverride) return;
    activeDirectionRef.current = directionId ?? "";
    if (directionId) {
      const [recommendationResult, previewResult] = await Promise.all([
        api<RecommendationSummary & { items: JobRecommendation[]; learned_feedback_count: number }>(`/jobs/recommendations?target_id=${encodeURIComponent(directionId)}&review_status=inbox&include_stale=true${selectedResume ? `&resume_id=${encodeURIComponent(selectedResume)}` : ""}`),
        api<SearchTermPreview>(`/search-agent/targets/${directionId}/search-preview`),
      ]);
      if (activeDirectionRef.current !== directionId) return;
      setRecommendations(recommendationResult.items);
      setLearnedFeedbackCount(recommendationResult.learned_feedback_count);
      setRecommendationSummary(recommendationResult);
      setSearchTermPreview(previewResult);
    } else {
      setRecommendations([]); setRecommendationSummary({ direction_matched_count: 0, exclusion_counts: {} }); setLearnedFeedbackCount(0); setSearchTermPreview(null);
    }
    const nextTargetId = activeTargetId && targetItems.items.some((item) => item.id === activeTargetId)
      ? activeTargetId : targetItems.items[0]?.id || "";
    if (nextTargetId !== activeTargetId) setActiveTargetId(nextTargetId);
    if (activeView === "targets" && nextTargetId) {
      const workspace = await api<TargetWorkspace>(`/target-jobs/${nextTargetId}/workspace`);
      setTargetWorkspace(workspace);
    }
    if (selectedApplication) {
      const refreshedApplication = ar.items.find((item) => item.id === selectedApplication.id);
      if (refreshedApplication) setSelectedApplication(refreshedApplication);
    }
    // The application workspace must never silently pick an arbitrary job from
    // the whole library.  Only a job the user explicitly added to "重点岗位"
    // can become the current application context.
    if (!selectedJob && targetItems.items[0]) setSelectedJob(targetItems.items[0].job_post_id);
    if (!selectedResume && r.items[0]) setSelectedResume(r.items[0].id);
  }

  useEffect(() => {
    refresh().catch((err) => setError(String(err)));
  }, []);

  useEffect(() => {
    const syncViewFromHash = () => {
      const nextView = window.location.hash.replace("#", "") as AppView;
      if (["home", "search", "directions", "targets", "resume", "prepare", "apply", "library", "settings"].includes(nextView)) {
        setActiveView(nextView);
      }
    };
    window.addEventListener("hashchange", syncViewFromHash);
    return () => window.removeEventListener("hashchange", syncViewFromHash);
  }, []);

  useEffect(() => {
    if (activeView === "targets" && activeTargetId) {
      loadTargetWorkspace(activeTargetId).catch((err) => setError(String(err)));
    }
  }, [activeView, activeTargetId]);

  useEffect(() => {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    if (window.localStorage.getItem("local-job-notifications") !== "enabled") return;
    const urgent = actionInbox.find(item => ["browser_action", "browser_ready", "automation_error"].includes(item.kind));
    if (!urgent) return;
    const lastId = window.localStorage.getItem("local-job-last-notification");
    if (lastId === urgent.id) return;
    const notification = new Notification("求职值班台需要你确认", { body: urgent.title });
    notification.onclick = () => {
      window.focus();
      window.location.hash = "search";
      notification.close();
    };
    window.localStorage.setItem("local-job-last-notification", urgent.id);
  }, [actionInbox]);

  useEffect(() => {
    const update = () => refreshOperationalState().catch(() => undefined);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") update(); }, 10000);
    const onVisible = () => { if (document.visibilityState === "visible") update(); };
    window.addEventListener("focus", update);
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", update); document.removeEventListener("visibilitychange", onVisible); };
  }, []);

  const latestEvidence = useMemo(() => evidence[0], [evidence]);

  async function importEvidence() {
    setError("");
    const item = await api<EvidenceItem>("/evidence/text", {
      method: "POST",
      body: JSON.stringify({
        title: evidenceTitle,
        text: evidenceText,
        source_url: sourceUrl || null,
        source_type: "manual_text",
        item_type: evidenceItemType,
      }),
    });
    if (evidenceItemType === "job_post") {
      await api<JobPost>(`/jobs/from-evidence/${item.id}`, { method: "POST" });
    } else if (evidenceItemType === "interview_exp") {
      await api<InterviewReport>(`/interview/from-evidence/${item.id}`, { method: "POST" });
    }
    setEvidenceText("");
    await refresh();
  }

  async function importUrl() {
    setError("");
    const item = await api<EvidenceItem>("/evidence/url", {
      method: "POST",
      body: JSON.stringify({
        url: urlToImport,
        title: urlToImport,
        item_type: evidenceItemType,
        parse_as_job: evidenceItemType === "job_post",
      }),
    });
    if (evidenceItemType === "interview_exp") {
      await api<InterviewReport>(`/interview/from-evidence/${item.id}`, { method: "POST" });
    }
    setUrlToImport("");
    await refresh();
  }

  async function importFile() {
    if (!fileToImport) return;
    setError("");
    const form = new FormData();
    form.append("file", fileToImport);
    form.append("item_type", evidenceItemType);
    const structured = /\.(json|csv)$/i.test(fileToImport.name);
    if (structured) {
      form.append("source_type", "user_upload");
      form.append("parse_as_job", String(evidenceItemType === "job_post"));
      const result = await api<StructuredEvidenceImportResponse>("/evidence/structured-file", {
        method: "POST",
        body: form,
      });
      if (result.errors.length > 0) setError(result.errors.join("\n"));
    } else {
      const item = await api<EvidenceItem>("/evidence/file", {
        method: "POST",
        body: form,
      });
      if (evidenceItemType === "job_post") {
        await api<JobPost>(`/jobs/from-evidence/${item.id}`, { method: "POST" });
      } else if (evidenceItemType === "interview_exp") {
        await api<InterviewReport>(`/interview/from-evidence/${item.id}`, { method: "POST" });
      }
    }
    setFileToImport(null);
    await refresh();
  }

  async function importResume() {
    setError(""); setResumeSavedNotice(""); setResumeImportBusy(true);
    try {
      const resume = await api<Resume>("/resumes", {
        method: "POST",
        body: JSON.stringify({ name: resumeName, text: resumeText }),
      });
      setSelectedResume(resume.id);
      setResumeText(resume.raw_text);
      await analyzeResumeRecord(resume.id);
      setResumeSavedNotice("简历已保存并完成首轮分析。请检查识别结果，再确认求职方向。");
      await refresh();
    } finally {
      setResumeImportBusy(false);
    }
  }

  async function analyzeResumeRecord(resumeId: string) {
    const analysis = await api<ResumeAnalysis>(`/resumes/${resumeId}/analyze`, { method: "POST" });
    const suggestions = await api<{ items: DirectionSuggestion[] }>("/search-agent/direction-suggestions", {
      method: "POST", body: JSON.stringify({ resume_id: resumeId, target_id: null }),
    });
    setResumeAnalysis(analysis);
    setDirectionSuggestions(suggestions.items);
    return analysis;
  }

  async function analyzeSelectedResume() {
    if (!selectedResume) return;
    setError(""); setResumeSavedNotice(""); setResumeImportBusy(true);
    try {
      await analyzeResumeRecord(selectedResume);
      setResumeSavedNotice("当前简历已重新分析。请检查识别结果和候选方向。");
      await refresh();
    } finally {
      setResumeImportBusy(false);
    }
  }

  async function updateRecognizedFact(fact: ResumeFact, status: "confirmed" | "denied") {
    setError("");
    await api<ResumeFact>(`/resumes/${fact.resume_id}/facts`, {
      method: "POST",
      body: JSON.stringify({
        fact_type: fact.fact_type, value: fact.value, status,
        source: "user_review", note: status === "confirmed" ? "用户确认识别正确" : "用户确认不应使用",
      }),
    });
    await refresh();
    if (resumeAnalysis?.resume.id === fact.resume_id) {
      const refreshed = await api<Resume>(`/resumes/${fact.resume_id}`);
      setResumeAnalysis(previous => previous ? { ...previous, resume: refreshed } : previous);
    }
  }

  async function loadJobVersions(jobId: string) {
    setError("");
    const result = await api<{ items: JobPostVersion[] }>(`/jobs/${jobId}/versions`);
    setJobVersions((previous) => ({ ...previous, [jobId]: result.items }));
  }

  async function deleteSelectedResume() {
    if (!selectedResume) return;
    setError("");
    const selected = resumes.find(item => item.id === selectedResume);
    const nextResume = resumes.find(item => item.id !== selectedResume);
    if (!window.confirm(`确定删除“${selected?.name || "当前简历"}”吗？相关分析和导出也会删除，此操作不可撤销。`)) {
      return;
    }
    setResumeDeleteBusy(true);
    try {
      await api<{ deleted: boolean }>(`/resumes/${selectedResume}`, { method: "DELETE" });
      setSelectedResume(nextResume?.id || "");
      setResumeName(nextResume?.name || "My Resume");
      setResumeText(nextResume?.raw_text || "");
      setResumeAnalysis(null);
      setResumeSavedNotice("当前简历已删除。共用同一原文的其他简历记录和文件不会受影响。");
      setReport(null);
      setPrepReport(null);
      setResumeExport(null);
      setResumeOptimization(null);
      setBrowserAssist(null);
      await refresh();
    } finally {
      setResumeDeleteBusy(false);
    }
  }

  async function loadResumeVersions() {
    if (!selectedResume) return;
    setError("");
    const result = await api<{ items: ResumeVersion[] }>(`/resumes/${selectedResume}/versions`);
    setResumeVersions(result.items);
    setResumeVersionDiff(null);
  }

  async function loadResumeVersionDiff(fromVersionId?: string, toVersionId?: string) {
    if (!selectedResume) return;
    setError("");
    const params = fromVersionId && toVersionId ? `?from_version_id=${encodeURIComponent(fromVersionId)}&to_version_id=${encodeURIComponent(toVersionId)}` : "";
    const result = await api<ResumeVersionDiff>(`/resumes/${selectedResume}/versions/diff${params}`);
    setResumeVersionDiff(result);
  }

  async function saveResumeFact() {
    if (!selectedResume) return;
    setError("");
    await api<ResumeFact>(`/resumes/${selectedResume}/facts`, {
      method: "POST",
      body: JSON.stringify({
        fact_type: factType,
        value: factValue,
        status: factStatus,
        source: "user",
        note: factNote || null,
      }),
    });
    setFactValue("");
    setFactNote("");
    await refresh();
  }

  async function saveMemoryItem() {
    setError("");
    await api<MemoryItem>("/memory", {
      method: "POST",
      body: JSON.stringify({
        memory_type: memoryType,
        key: memoryKey,
        value: memoryValue,
        status: "active",
        source: "user",
        note: memoryNote || null,
        metadata: {},
      }),
    });
    setMemoryKey("");
    setMemoryValue("");
    setMemoryNote("");
    await refresh();
  }

  async function archiveMemoryItem(memoryId: string) {
    setError("");
    await api<MemoryItem>(`/memory/${memoryId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: "archived" }),
    });
    await refresh();
  }

  async function analyze() {
    setError("");
    const result = await api<MatchReport>("/matching/analyze", {
      method: "POST",
      body: JSON.stringify({ resume_id: selectedResume, job_post_id: selectedJob }),
    });
    setReport(result);
  }

  async function generatePreparation() {
    setError("");
    const result = await api<PreparationReport>("/preparation/generate", {
      method: "POST",
      body: JSON.stringify({ resume_id: selectedResume, job_post_id: selectedJob, interview_scope: prepScope }),
    });
    setPrepReport(result);
    await refresh();
  }

  async function createApplicationRecord() {
    setError("");
    const result = await api<ApplicationRecord>("/applications", {
      method: "POST",
      body: JSON.stringify({
        job_post_id: selectedJob,
        resume_id: selectedResume || null,
        status: applicationStatus,
        notes: applicationNotes || null,
      }),
    });
    setSelectedApplication(result);
    setApplicationStatus(result.status);
    setApplicationNotes(result.notes ?? "");
    await loadApplicationEvents(result.id);
    await refresh();
  }

  async function loadApplicationRecord(applicationId: string) {
    const result = await api<ApplicationRecord>(`/applications/${applicationId}`);
    setSelectedApplication(result);
    setSelectedJob(result.job_post_id);
    if (result.resume_id) setSelectedResume(result.resume_id);
    setResumeExport(null);
    setResumeOptimization(null);
    setBrowserAssist(null);
    setApplicationStatus(result.status);
    setApplicationNotes(result.notes ?? "");
    await loadApplicationEvents(result.id);
  }

  async function openActiveTargetProgress() {
    const target = targetWorkspace?.target_job;
    if (!target) return;
    setSelectedJob(target.job_post_id);
    if (target.resume_id) setSelectedResume(target.resume_id);
    const existing = applications.find(item => item.job_post_id === target.job_post_id);
    if (existing) {
      await loadApplicationRecord(existing.id);
    } else {
      setSelectedApplication(null); setApplicationEvents([]); setApplicationStatus("draft");
      setApplicationNotes(""); setResumeExport(null); setResumeOptimization(null); setBrowserAssist(null);
    }
    navigate("apply");
  }

  async function selectApplicationJob(jobId: string) {
    setSelectedJob(jobId);
    const existing = applications.find(item => item.job_post_id === jobId);
    if (existing) {
      await loadApplicationRecord(existing.id);
      return;
    }
    setSelectedApplication(null);
    setApplicationEvents([]);
    setApplicationStatus("draft");
    setApplicationNotes("");
    setResumeExport(null);
    setResumeOptimization(null);
    setBrowserAssist(null);
    const target = targetJobs.find(item => item.job_post_id === jobId);
    if (target?.resume_id) setSelectedResume(target.resume_id);
  }

  async function loadApplicationEvents(applicationId: string) {
    const result = await api<{ items: ApplicationEventRecord[] }>(`/applications/${applicationId}/events`);
    setApplicationEvents(result.items);
  }

  async function updateApplicationRecord() {
    if (!selectedApplication) return;
    setError("");
    const result = await api<ApplicationRecord>(`/applications/${selectedApplication.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        status: applicationStatus,
        resume_id: selectedResume || selectedApplication.resume_id || null,
        notes: applicationNotes || null,
      }),
    });
    setSelectedApplication(result);
    await refresh();
  }

  async function generateApplicationMaterials() {
    if (!selectedApplication) return;
    setError("");
    const result = await api<ApplicationRecord>(`/applications/${selectedApplication.id}/materials`, { method: "POST" });
    setSelectedApplication(result);
    setApplicationStatus(result.status);
    setApplicationNotes(result.notes ?? "");
    await refresh();
  }

  async function generateBrowserAssist() {
    if (!selectedApplication) return;
    setError("");
    const result = await api<BrowserAssistRecord>(`/applications/${selectedApplication.id}/browser-assist`, { method: "POST" });
    setBrowserAssist(result);
    await loadApplicationEvents(selectedApplication.id);
    await refresh();
  }

  async function generateResumeExport(format = "markdown") {
    if (!selectedApplication) return;
    setError("");
    const result = await api<ResumeExportRecord>(`/applications/${selectedApplication.id}/resume-export`, {
      method: "POST",
      body: JSON.stringify({ format }),
    });
    setResumeExport(result);
  }

  async function generateResumeOptimization() {
    if (!selectedApplication) return;
    setError("");
    const result = await api<ResumeOptimizationRecord>(`/applications/${selectedApplication.id}/resume-optimization`, {
      method: "POST",
    });
    setResumeOptimization(result);
  }

  async function applyResumeOptimizationItem(index: number) {
    if (!resumeOptimization) return;
    setError("");
    await api<ResumeOptimizationApplyResult>(`/applications/resume-optimizations/${resumeOptimization.id}/apply`, {
      method: "POST",
      body: JSON.stringify({
        items: [{ source: "needs_confirmation", index, status: "confirmed" }],
      }),
    });
    await refresh();
  }

  async function createApplicationEvent() {
    if (!selectedApplication) return;
    setError("");
    await api<ApplicationEventRecord>(`/applications/${selectedApplication.id}/events`, {
      method: "POST",
      body: JSON.stringify({
        event_type: eventType,
        title: eventTitle,
        note: eventNote || null,
        due_at: eventDueAt || null,
      }),
    });
    setEventTitle("");
    setEventDueAt("");
    setEventNote("");
    await loadApplicationEvents(selectedApplication.id);
    await refresh();
  }

  async function updateApplicationEventStatus(eventId: string, status: string) {
    if (!selectedApplication) return;
    setError("");
    await api<ApplicationEventRecord>(`/applications/events/${eventId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
    await loadApplicationEvents(selectedApplication.id);
    await refresh();
  }

  async function searchEvidence() {
    setError("");
    const result = await api<SearchResult>("/rag/search", {
      method: "POST",
      body: JSON.stringify({ query: searchQuery, limit: 5, interviews_only: interviewsOnly }),
    });
    setSearchResult(result);
  }

  async function createUrlTask() {
    setError("");
    const urls = taskUrls.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const endpoint = taskSourceMode === "job_board"
      ? "/tasks/job-board-batch"
      : taskSourceMode === "interview_source"
        ? "/tasks/interview-source-batch"
        : taskSourceMode === "article"
          ? "/tasks/article-batch"
          : "/tasks/url-batch";
    const task = await api<SearchTask>(endpoint, {
      method: "POST",
      body: JSON.stringify({ name: taskName, urls, parse_as_job: true }),
    });
    setTaskUrls("");
    setSelectedTask(task);
    await refresh();
    pollTask(task.id).catch((err) => setError(String(err)));
  }

  async function createCareerTask() {
    setError("");
    const start_urls = careerStartUrls.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const keywords = careerKeywords.split(",").map((item) => item.trim()).filter(Boolean);
    const task = await api<SearchTask>("/tasks/company-career", {
      method: "POST",
      body: JSON.stringify({
        name: careerTaskName,
        start_urls,
        keywords,
        max_pages: careerMaxPages,
        rate_limit_seconds: careerRateLimit,
        parse_as_job: true,
      }),
    });
    setSelectedTask(task);
    await refresh();
    pollTask(task.id).catch((err) => setError(String(err)));
  }

  async function loadTask(taskId: string) {
    const task = await api<SearchTask>(`/tasks/${taskId}`);
    setSelectedTask(task);
  }

  async function rerunTask(taskId: string) {
    setError("");
    const task = await api<SearchTask>(`/tasks/${taskId}/rerun`, { method: "POST" });
    setSelectedTask(task);
    await refresh();
    pollTask(task.id).catch((err) => setError(String(err)));
  }

  async function createJobBoardSearchTask() {
    setError("");
    const start_urls = jobBoardSearchUrls.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const keywords = jobBoardSearchKeywords.split(",").map((item) => item.trim()).filter(Boolean);
    const task = await api<SearchTask>("/tasks/job-board-search", {
      method: "POST",
      body: JSON.stringify({
        name: jobBoardSearchTaskName,
        start_urls,
        keywords,
        max_results: jobBoardSearchMaxResults,
        rate_limit_seconds: jobBoardSearchRateLimit,
        parse_as_job: true,
      }),
    });
    setSelectedTask(task);
    await refresh();
    pollTask(task.id).catch((err) => setError(String(err)));
  }

  async function recoverUnfinishedTasks() {
    setError("");
    const recovery = await api<TaskRecoveryResponse>("/tasks/recover-unfinished", { method: "POST" });
    await refresh();
    if (recovery.items[0]) {
      setSelectedTask(await api<SearchTask>(`/tasks/${recovery.items[0].task_id}`));
      pollTask(recovery.items[0].task_id).catch((err) => setError(String(err)));
    }
  }

  async function pollTask(taskId: string) {
    for (let index = 0; index < 6; index += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1200));
      const task = await api<SearchTask>(`/tasks/${taskId}`);
      setSelectedTask(task);
      const done = ["completed", "partial_failed", "failed"].includes(task.status);
      await refresh();
      if (done) return;
    }
  }

  async function saveCredibilityWeights() {
    setError("");
    const updated = await api<CredibilityProfile>("/credibility/default/source-type", {
      method: "PUT",
      body: JSON.stringify({ source_type: sourceTypeWeights }),
    });
    setCredibility(updated);
    setSourceTypeWeights(updated.weights.source_type ?? {});
  }

  const splitValues = (value: string) => value.split(/[,，\n]/).map((item) => item.trim()).filter(Boolean);

  function applyDirectionDraft(target: JobSearchTarget) {
    setTargetName(target.name); setTargetPreferenceText(target.preference_text || ""); setTargetRoles(target.roles.join(", ")); setTargetCities(target.cities.join(", "));
    setTargetCompanyPreferences((target.company_preferences || []).join(", "));
    setTargetInclude(target.include_keywords.join(", ")); setTargetExclude(target.exclude_keywords.join(", "));
    setTargetRoleAliases(target.role_aliases.join(", ")); setTargetLocked(target.locked_keywords.join(", "));
    setTargetSuggested(target.suggested_keywords.join(", ")); setTargetSearchMode(target.search_mode);
    setTargetSalaryMin(target.salary_min_k == null ? "" : String(target.salary_min_k));
    setTargetSalaryMax(target.salary_max_k == null ? "" : String(target.salary_max_k));
    setTargetExperience((target.experiences?.length ? target.experiences : target.experience ? [target.experience] : []).join(", ")); setTargetEducation(target.education || "");
    setTargetIndustries(target.industries.join(", ")); setTargetCompanySizes(target.company_sizes.join(", "));
    setTargetWorkModes(target.work_modes.join(", ")); setTargetCandidateType((target.candidate_types?.length ? target.candidate_types : target.candidate_type ? [target.candidate_type] : ["社招"]).join(", "));
    setTargetJobType(target.job_type || "全职");
  }

  async function createSearchTarget() {
    setError("");
    setDirectionBusy("save");
    const path = activeDirectionId ? `/search-agent/targets/${activeDirectionId}` : "/search-agent/targets";
    try {
      const saved = await api<JobSearchTarget>(path, {
      method: activeDirectionId ? "PUT" : "POST",
      body: JSON.stringify({
        name: targetName, preference_text: targetPreferenceText || null, company_preferences: splitValues(targetCompanyPreferences), roles: splitValues(targetRoles), cities: splitValues(targetCities),
        salary_min_k: targetSalaryMin ? Number(targetSalaryMin) : null,
        salary_max_k: targetSalaryMax ? Number(targetSalaryMax) : null,
        experience: splitValues(targetExperience)[0] || null, experiences: splitValues(targetExperience), education: targetEducation || null,
        candidate_type: splitValues(targetCandidateType)[0] || null, candidate_types: splitValues(targetCandidateType), job_type: targetJobType || null,
        include_keywords: splitValues(targetInclude), exclude_keywords: splitValues(targetExclude),
        role_aliases: splitValues(targetRoleAliases), locked_keywords: splitValues(targetLocked),
        suggested_keywords: splitValues(targetSuggested), search_mode: targetSearchMode,
        industries: splitValues(targetIndustries), company_sizes: splitValues(targetCompanySizes),
        work_modes: splitValues(targetWorkModes), enabled: true,
      }),
      });
      activeDirectionRef.current = saved.id;
      setActiveDirectionId(saved.id);
      setSearchTargets(previous => {
        const withoutSaved = previous.filter(item => item.id !== saved.id);
        return [saved, ...withoutSaved];
      });
      applyDirectionDraft(saved);
      await refresh(saved.id);
    } finally {
      setDirectionBusy("");
    }
  }

  function selectDirection(targetId: string) {
    const target = searchTargets.find(item => item.id === targetId);
    if (!target) return;
    activeDirectionRef.current = target.id;
    setActiveDirectionId(target.id);
    applyDirectionDraft(target);
    setDirectionSuggestions([]);
    Promise.all([
      api<RecommendationSummary & { items: JobRecommendation[]; learned_feedback_count: number }>(`/jobs/recommendations?target_id=${encodeURIComponent(targetId)}&review_status=inbox&include_stale=true${selectedResume ? `&resume_id=${encodeURIComponent(selectedResume)}` : ""}`),
      api<SearchTermPreview>(`/search-agent/targets/${targetId}/search-preview`),
    ]).then(([result, preview]) => { if (activeDirectionRef.current !== targetId) return; setRecommendations(result.items); setRecommendationSummary(result); setLearnedFeedbackCount(result.learned_feedback_count); setSearchTermPreview(preview); }).catch(err => setError(String(err)));
  }

  function newDirection() {
    activeDirectionRef.current = "";
    setActiveDirectionId(""); setTargetName("新的求职方向"); setTargetPreferenceText(""); setTargetCompanyPreferences(""); setDirectionIntent(null); setTargetRoles(""); setTargetCities("");
    setTargetInclude(""); setTargetExclude(""); setTargetRoleAliases(""); setTargetLocked(""); setTargetSuggested("");
    setTargetSalaryMin(""); setTargetSalaryMax(""); setTargetExperience(""); setTargetEducation("");
    setTargetIndustries(""); setTargetCompanySizes(""); setTargetWorkModes("");
    setTargetCandidateType("社招"); setTargetJobType("全职");
    setTargetSearchMode("balanced"); setDirectionSuggestions([]); setSearchTermPreview(null);
  }

  async function analyzeDirectionIntent() {
    if (!targetPreferenceText.trim()) return;
    setDirectionBusy("intent"); setError("");
    try {
      const result = await api<SearchIntent>("/search-agent/intent-preview", {
        method: "POST", body: JSON.stringify({ text: targetPreferenceText }),
      });
      const merge = (current: string, incoming: string[]) => splitValues(`${current},${incoming.join(",")}`).filter((value, index, all) => all.indexOf(value) === index).join(", ");
      if (result.roles.length) setTargetRoles(previous => previous.trim() ? previous : result.roles.join(", "));
      if (result.cities.length) setTargetCities(result.cities.join(", "));
      if (result.company_sizes.length) setTargetCompanySizes(result.company_sizes.join(", "));
      if (result.experiences?.length || result.experience) setTargetExperience((result.experiences?.length ? result.experiences : [result.experience!]).join(", "));
      if (result.candidate_types?.length || result.candidate_type) setTargetCandidateType((result.candidate_types?.length ? result.candidate_types : [result.candidate_type!]).join(", "));
      if (result.job_type) setTargetJobType(result.job_type);
      if (result.industries.length) setTargetIndustries(previous => merge(previous, result.industries));
      if (result.include_keywords.length) setTargetInclude(previous => merge(previous, result.include_keywords));
      if (result.exclude_keywords.length) setTargetExclude(previous => merge(previous, result.exclude_keywords));
      setDirectionIntent(result);
    } finally { setDirectionBusy(""); }
  }

  async function suggestSearchDirections() {
    if (!selectedResume) return 0;
    setDirectionBusy("suggest"); setError("");
    try {
      const result = await api<{ items: DirectionSuggestion[] }>("/search-agent/direction-suggestions", {
        method: "POST", body: JSON.stringify({ resume_id: selectedResume, target_id: activeDirectionId || null }),
      });
      setDirectionSuggestions(result.items);
      return result.items.length;
    } finally { setDirectionBusy(""); }
  }

  function acceptDirectionSuggestion(item: DirectionSuggestion) {
    if (item.kind === "role" && !splitValues(targetRoles).length) {
      setTargetRoles(item.value);
      if (!targetName || targetName === "新的求职方向") setTargetName(item.value);
    } else if (item.kind === "role") setTargetRoleAliases(splitValues(`${targetRoleAliases},${item.value}`).filter((value, index, all) => all.indexOf(value) === index).join(", "));
    else setTargetSuggested(splitValues(`${targetSuggested},${item.value}`).filter((value, index, all) => all.indexOf(value) === index).join(", "));
    setDirectionSuggestions(items => items.filter(candidate => candidate !== item));
  }

  async function startDailySearch(targetId: string) {
    setDailyRunBusy(true); setError("");
    try {
      await api<DailySearchRun>("/search-agent/daily-runs", {
        method: "POST", body: JSON.stringify({ target_id: targetId, include_public_search: true, search_base_url: searchBaseUrl || null }),
      });
      window.setTimeout(() => refresh().catch(err => setError(String(err))), 1200);
      await refresh();
    } finally { setDailyRunBusy(false); }
  }

  async function refreshCompanyJobs(targetId: string) {
    setDailyRunBusy(true); setError("");
    try {
      await api<DailySearchRun>("/search-agent/daily-runs", {
        method: "POST", body: JSON.stringify({
          target_id: targetId,
          include_public_search: false,
          include_platform_search: false,
          search_base_url: searchBaseUrl || null,
        }),
      });
      [1500, 5000, 12000, 30000, 60000].forEach(delay => window.setTimeout(
        () => refresh().catch(err => setError(String(err))), delay,
      ));
      await refresh();
    } finally { setDailyRunBusy(false); }
  }

  async function discoverTargetCompanies(targetId: string) {
    setCompanyDiscoveryBusy(true); setError("");
    try {
      const result = await api<CompanyDiscovery>("/search-agent/company-discovery", {
        method: "POST",
        body: JSON.stringify({
          target_id: targetId, resume_id: selectedResume || null,
          max_companies: 50, jobs_per_company: 100,
          search_base_url: searchBaseUrl || null, execute_immediately: true,
        }),
      });
      setTargetCompanies(previous => [
        ...previous.filter(item => item.target_id !== targetId), ...result.companies,
      ]);
      [2000, 8000, 20000, 45000].forEach(delay => window.setTimeout(
        () => refresh().catch(err => setError(String(err))), delay,
      ));
      await refresh();
    } finally { setCompanyDiscoveryBusy(false); }
  }

  async function refreshOperationalState() {
    const [runs, plans, inbox, browser, policies, pairingStatus] = await Promise.allSettled([
      api<DailySearchRun[]>("/search-agent/daily-runs"),
      api<SearchPlan[]>("/search-agent/plans"),
      api<ActionInboxItem[]>("/search-agent/action-inbox"),
      api<{ items: BrowserTask[] }>("/browser/tasks"),
      api<AutomationPolicy[]>("/automation/policies"),
      api<BrowserPairingStatus>("/browser/pairings/status"),
    ]);
    if (runs.status === "fulfilled") setDailyRuns(runs.value);
    if (plans.status === "fulfilled") setSearchPlans(plans.value);
    if (inbox.status === "fulfilled") setActionInbox(inbox.value);
    if (browser.status === "fulfilled") setBrowserTasks(browser.value.items);
    if (policies.status === "fulfilled") setAutomationPolicies(policies.value);
    if (pairingStatus.status === "fulfilled") setBrowserPairingStatus(pairingStatus.value);
    setOperationalRefreshedAt(Date.now());
  }

  async function clearAllJobData() {
    if (!window.confirm("清空全部岗位数据？这会删除岗位、原始缓存、截图、岗位分析/投递关联、搜索运行记录和待执行的招聘平台任务。简历与求职方向会保留。此操作不可撤销。")) return;
    setJobsClearing(true); setError("");
    try {
      await api<{ deleted_jobs: number }>("/jobs", { method: "DELETE" });
      setSelectedJob(""); setRecommendations([]); setRecommendationSummary({ direction_matched_count: 0, exclusion_counts: {} }); setTargetWorkspace(null); setReport(null); setPrepReport(null);
      await refresh();
      await refreshOperationalState();
    } finally { setJobsClearing(false); }
  }

  async function openTodayAction(item: ActionInboxItem) {
    if (item.kind === "browser_action" && item.related_id) {
      await resumeBrowserTask(item.related_id);
      navigate("search");
      return;
    }
    if ((item.kind === "target_action" || item.kind === "practice_action") && item.related_id) {
      await loadTargetWorkspace(item.related_id, item.kind === "practice_action" ? "practice" : "overview");
      navigate("targets");
      return;
    }
    if (item.kind === "application_action" && item.related_id) {
      await loadApplicationRecord(item.related_id);
      navigate("apply");
      return;
    }
    if (item.kind === "automation_error" && item.related_id) selectDirection(item.related_id);
    navigate(item.action_view as AppView);
  }

  async function saveAutomationPolicy(payload: { enabled: boolean; run_time_local: string; include_public_search: boolean; include_platform_search: boolean }) {
    if (!activeDirectionId) return;
    setDirectionBusy("automation"); setError("");
    try {
      await api<AutomationPolicy>(`/automation/policies/${activeDirectionId}`, {
        method: "PUT", body: JSON.stringify({
          ...payload, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Shanghai",
          platform_connectors: ["boss_browser", "liepin_browser", "zhaopin_browser"],
          search_base_url: searchBaseUrl || null,
        }),
      });
      await refresh();
    } finally { setDirectionBusy(""); }
  }

  async function requestLocalNotifications() {
    if (!("Notification" in window)) throw new Error("当前浏览器不支持本机通知");
    const permission = await Notification.requestPermission();
    if (permission === "granted") window.localStorage.setItem("local-job-notifications", "enabled");
    else window.localStorage.removeItem("local-job-notifications");
    return permission;
  }

  async function createTargetCompany() {
    setError("");
    await api<TargetCompany>("/search-agent/companies", {
      method: "POST",
      body: JSON.stringify({
        name: companyName, aliases: [], official_url: companyOfficialUrl || null,
        career_url: companyCareerUrl || null, target_keywords: splitValues(targetRoles), enabled: true,
      }),
    });
    setCompanyName("");
    await refresh();
  }

  async function createSearchPlan() {
    if (!searchTargets[0]) return;
    setError("");
    await api<SearchPlan>("/search-agent/plans", {
      method: "POST",
      body: JSON.stringify({
        target_id: searchTargets[0].id, company_ids: targetCompanies.filter((item) => item.enabled).map((item) => item.id),
        include_public_search: true, search_base_url: searchBaseUrl || null, public_sites: [],
        max_results_per_step: 20, max_pages_per_company: 20, max_depth: 2,
        rate_limit_seconds: 1, platform_modes: platformMode ? [platformMode] : [],
        platform_connectors: platformMode ? [platformConnector] : [],
        platform_search_urls: platformSearchUrl ? { [platformConnector]: platformSearchUrl } : {},
      }),
    });
    await refresh();
  }

  async function executeSearchPlan(planId: string) {
    setError("");
    await api<SearchPlan>(`/search-agent/plans/${planId}/execute`, { method: "POST" });
    window.setTimeout(() => refresh().catch((err) => setError(String(err))), 1200);
  }

  async function updateJobReview(jobId: string, reviewStatus: "inbox" | "ignored", reason?: string) {
    setError("");
    await api<JobPost>(`/jobs/${jobId}/review`, {
      method: "PATCH", body: JSON.stringify({ review_status: reviewStatus, reason: reason || null, target_id: activeDirectionId || searchTargets[0]?.id || null }),
    });
    await refresh();
  }

  async function createBrowserPairing() {
    setError("");
    const pairing = await api<BrowserPairing>("/browser/pairings", {
      method: "POST", body: JSON.stringify({ name: "Chrome extension", expires_in_days: null }),
    });
    setBrowserPairing(pairing);
    setBrowserPairingStatus({ state: "waiting_verification", pairing_id: pairing.pairing_id, name: "Chrome extension" });
  }

  async function disconnectBrowserPairing() {
    const pairingId = browserPairingStatus.pairing_id;
    if (!pairingId || !window.confirm("解除浏览器扩展连接？解除后扩展需要重新输入一次连接口令。")) return;
    setError("");
    await api<{ disconnected: boolean }>(`/browser/pairings/${pairingId}`, { method: "DELETE" });
    setBrowserPairing(null);
    setBrowserPairingStatus({ state: "not_configured" });
  }

  async function resumeBrowserTask(taskId: string) {
    setError("");
    await api<BrowserTask>(`/browser/tasks/${taskId}/resume`, { method: "POST" });
    await refresh();
  }

  async function createCurrentPageTask() {
    setError("");
    await api<BrowserTask>("/browser/tasks", {
      method: "POST",
      body: JSON.stringify({
        platform: platformConnector.replace("_browser", ""), mode: "current_page", query: {}, max_pages: 1, max_jobs: 1,
      }),
    });
    await refresh();
  }

  async function saveModelSettings() {
    if (!modelSettingsDraft) return;
    setError("");
    const updated = await api<ModelSettings>("/settings/model", {
      method: "PUT",
      body: JSON.stringify({
        provider: modelSettingsDraft.provider,
        base_url: modelSettingsDraft.base_url,
        model: modelSettingsDraft.model,
        embedding_model: modelSettingsDraft.embedding_model,
        api_key: apiKeyDraft.trim() || null,
        local_only: modelSettingsDraft.local_only,
        allow_remote_resume: modelSettingsDraft.allow_remote_resume,
        allow_remote_evidence: modelSettingsDraft.allow_remote_evidence,
      }),
    });
    setModelSettings(updated);
    setModelSettingsDraft(updated);
    setApiKeyDraft("");
    setModelConnectionTest(null);
  }

  function selectModelProvider(providerId: string) {
    const preset = providerPresets.find((item) => item.id === providerId);
    if (!preset) return;
    setApiKeyDraft("");
    setModelConnectionTest(null);
    setModelSettingsDraft((previous) => previous && {
      ...previous,
      provider: preset.id,
      base_url: preset.base_url,
      model: preset.default_model,
      local_only: preset.region === "local",
      allow_remote_resume: preset.region === "local" ? false : previous.allow_remote_resume,
      allow_remote_evidence: preset.region === "local" ? false : previous.allow_remote_evidence,
      api_key_configured: modelSettings?.provider === preset.id ? modelSettings.api_key_configured : false,
      api_key_masked: modelSettings?.provider === preset.id ? modelSettings.api_key_masked : null,
      secret_storage: modelSettings?.provider === preset.id ? modelSettings.secret_storage : "none",
    });
  }

  async function testSavedModelSettings() {
    setError("");
    const result = await api<ModelConnectionTest>("/settings/model/test", { method: "POST" });
    setModelConnectionTest(result);
  }

  async function saveAndTestModelSettings() {
    await saveModelSettings();
    await testSavedModelSettings();
  }

  async function deleteSavedApiKey() {
    setError("");
    const updated = await api<ModelSettings>("/settings/model/api-key", { method: "DELETE" });
    setModelSettings(updated);
    setModelSettingsDraft(updated);
    setApiKeyDraft("");
    setModelConnectionTest(null);
  }

  async function saveRagSettings() {
    if (!ragSettingsDraft) return;
    setError("");
    const updated = await api<RagStatus>("/rag/settings", {
      method: "PUT",
      body: JSON.stringify({
        retriever: ragSettingsDraft.retriever,
        vector_store: ragSettingsDraft.vector_store,
        embedding_provider: ragSettingsDraft.embedding_provider,
        embedding_model: ragSettingsDraft.embedding_model || null,
        top_k: ragSettingsDraft.top_k,
        min_score: ragSettingsDraft.min_score,
      }),
    });
    setRagStatus(updated);
    setRagSettingsDraft(updated.settings);
  }

  async function rebuildRagIndex() {
    setError("");
    const updated = await api<RagStatus>("/rag/reindex", { method: "POST" });
    setRagStatus(updated);
    setRagSettingsDraft(updated.settings);
  }

  async function saveEvidenceCredibility(evidenceId: string) {
    setError("");
    const rawValue = credibilityDrafts[evidenceId]?.trim();
    const payload = {
      credibility_user: rawValue ? Number(rawValue) : null,
    };
    await api<EvidenceItem>(`/evidence/${evidenceId}/credibility`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    await refresh();
  }

  async function createInterviewReport(evidenceId: string) {
    setError("");
    await api<InterviewReport>(`/interview/from-evidence/${evidenceId}`, { method: "POST" });
    await refresh();
  }

  async function loadTargetWorkspace(targetId: string, tab = targetTab) {
    setError("");
    setActiveTargetId(targetId);
    setTargetTab(tab);
    const [workspace, practice, debriefs] = await Promise.all([
      api<TargetWorkspace>(`/target-jobs/${targetId}/workspace`),
      api<PracticeItem[]>(`/target-jobs/${targetId}/practice`),
      api<InterviewDebrief[]>(`/target-jobs/${targetId}/debriefs`),
    ]);
    setTargetWorkspace(workspace);
    setPracticeItems(practice);
    setInterviewDebriefs(debriefs);
  }

  async function addJobToTargets(jobId: string) {
    setError("");
    const workspace = await api<TargetWorkspace>("/target-jobs/campaigns", {
      method: "POST",
      body: JSON.stringify({ job_post_id: jobId, resume_id: selectedResume || null, collect_interviews: true }),
    });
    await refresh();
    setTargetWorkspace(workspace);
    setActiveTargetId(workspace.target_job.id);
    setTargetTab("overview");
    navigate("targets");
  }

  async function updateActiveTarget(payload: Record<string, unknown>) {
    if (!activeTargetId) return;
    setError("");
    await api<TargetJob>(`/target-jobs/${activeTargetId}`, { method: "PATCH", body: JSON.stringify(payload) });
    await refresh();
    await loadTargetWorkspace(activeTargetId);
  }

  async function analyzeActiveTarget() {
    if (!activeTargetId) return;
    setTargetBusy("match");
    setError("");
    try {
      await api<MatchReport>(`/target-jobs/${activeTargetId}/match`, { method: "POST" });
      await refresh();
      await loadTargetWorkspace(activeTargetId, "match");
    } finally {
      setTargetBusy("");
    }
  }

  async function searchActiveTargetInterviews() {
    if (!activeTargetId) return;
    setTargetBusy("interview");
    setError("");
    try {
      await api(`/target-jobs/${activeTargetId}/interview-search`, { method: "POST" });
      await refresh();
      await loadTargetWorkspace(activeTargetId, "interview");
    } finally {
      setTargetBusy("");
    }
  }

  async function refreshActiveTargetEvidence() {
    if (!activeTargetId) return;
    setTargetBusy("interview");
    setError("");
    try {
      await api(`/target-jobs/${activeTargetId}/interview-intelligence/refresh`, { method: "POST" });
      await loadTargetWorkspace(activeTargetId, "interview");
    } finally {
      setTargetBusy("");
    }
  }

  async function prepareActiveTarget() {
    if (!activeTargetId) return;
    setTargetBusy("preparation");
    setError("");
    try {
      await api<PreparationReport>(`/target-jobs/${activeTargetId}/preparation?interview_scope=strict`, { method: "POST" });
      await refresh();
      await loadTargetWorkspace(activeTargetId, "preparation");
    } finally {
      setTargetBusy("");
    }
  }

  async function generateActivePractice() {
    if (!activeTargetId) return;
    setTargetBusy("practice"); setError("");
    try {
      setPracticeItems(await api<PracticeItem[]>(`/target-jobs/${activeTargetId}/practice/generate`, { method: "POST" }));
      await loadTargetWorkspace(activeTargetId, "practice");
    } finally { setTargetBusy(""); }
  }

  async function updateActivePractice(itemId: string, payload: { user_answer?: string; status?: string }) {
    if (!activeTargetId) return;
    const updated = await api<PracticeItem>(`/target-jobs/${activeTargetId}/practice/${itemId}`, {
      method: "PATCH", body: JSON.stringify(payload),
    });
    setPracticeItems(items => items.map(item => item.id === updated.id ? updated : item));
    const workspace = await api<TargetWorkspace>(`/target-jobs/${activeTargetId}/workspace`);
    setTargetWorkspace(workspace);
  }

  async function saveActiveDebrief(payload: Record<string, unknown>) {
    if (!activeTargetId) return;
    setTargetBusy("debrief"); setError("");
    try {
      await api<InterviewDebrief>(`/target-jobs/${activeTargetId}/debriefs`, {
        method: "POST", body: JSON.stringify(payload),
      });
      await refresh();
      await loadTargetWorkspace(activeTargetId, "practice");
    } finally { setTargetBusy(""); }
  }

  async function deleteEvidenceItem(evidenceId: string) {
    setError("");
    if (!window.confirm("Delete this evidence and derived records?")) {
      return;
    }
    await api<{ deleted: boolean }>(`/evidence/${evidenceId}`, { method: "DELETE" });
    await refresh();
  }

  const waitingBrowserCount = browserTasks.filter((task) => task.status === "waiting_user" || task.status === "ready").length;
  const currentResume = resumeAnalysis?.resume.id === selectedResume
    ? resumeAnalysis.resume
    : resumes.find(item => item.id === selectedResume) || null;
  const currentResumeAnalysis: ResumeAnalysis | null = resumeAnalysis?.resume.id === selectedResume
    ? resumeAnalysis
    : currentResume ? {
      resume: currentResume,
      summary: String(currentResume.profile.analysis_summary || `已从“${currentResume.name}”识别出一版本地求职画像，请确认后再用于匹配。`),
      skills: currentResume.profile.skills || [],
      education: currentResume.profile.education || [],
      experience_highlights: Array.isArray(currentResume.profile.experience_highlights) ? currentResume.profile.experience_highlights as string[] : [],
      experience_groups: Array.isArray(currentResume.profile.experience_groups) ? currentResume.profile.experience_groups as ResumeExperienceGroup[] : [],
      direction_candidates: Array.isArray(currentResume.profile.direction_candidates) ? currentResume.profile.direction_candidates as string[] : [],
      ai_enhanced: currentResume.profile.ai_enhanced === true,
      analysis_reason: typeof currentResume.profile.analysis_reason === "string" ? currentResume.profile.analysis_reason : null,
    } : null;
  const pendingResumeFacts = currentResumeAnalysis?.resume.facts.filter(item => item.status === "inferred") || [];
  const reviewedResumeFacts = currentResumeAnalysis?.resume.facts.filter(item => item.status !== "inferred")
    .sort((left, right) => Number(right.status === "confirmed") - Number(left.status === "confirmed")) || [];
  const contextJobId = selectedApplication?.job_post_id || selectedJob;
  const applicationContextJob = jobs.find(item => item.id === contextJobId) || targetJobs.find(item => item.job_post_id === contextJobId)?.job;
  const applicationContextResume = resumes.find(item => item.id === (selectedApplication?.resume_id || selectedResume));
  const applicationTargetJobs = targetJobs.filter((target, index, all) => all.findIndex(item => item.job_post_id === target.job_post_id) === index);
  const applicationStage = selectedApplication?.status || applicationStatus;
  const selectedProviderPreset = providerPresets.find((item) => item.id === modelSettingsDraft?.provider);
  const viewMeta: Record<AppView, { eyebrow: string; title: string; description: string }> = {
    home: { eyebrow: "求职值班台", title: "今天", description: "只处理真正需要你决定的事情。" },
    search: { eyebrow: "岗位推荐", title: "岗位推荐", description: "系统负责寻找和整理，你只判断是否感兴趣。" },
    directions: { eyebrow: "我的求职设置", title: "求职方向", description: "控制核心岗位词、扩展范围和排除条件。" },
    targets: { eyebrow: "岗位作战室", title: "重点岗位", description: "围绕具体岗位串联匹配、面经、准备和进度。" },
    resume: { eyebrow: "我的资料", title: "简历匹配", description: "只用真实、可确认的经历判断匹配与差距。" },
    prepare: { eyebrow: "准备工具", title: "面试准备", description: "从岗位、面经和本地证据中整理准备重点。" },
    apply: { eyebrow: "求职进度", title: "投递跟进", description: "准备材料，记录节点，把下一次行动留在时间线上。" },
    library: { eyebrow: "工具与数据", title: "资料库", description: "管理原文、快照、用户记忆和本地引用。" },
    settings: { eyebrow: "工具与数据", title: "设置", description: "配置模型、检索方式、来源权重和本地依赖。" },
  };
  const navigate = (view: AppView) => {
    window.location.hash = view;
    setActiveView(view);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <AppShell activeView={activeView} onNavigate={navigate} counts={{ jobs: jobs.length, applications: applications.length, waitingBrowser: waitingBrowserCount }}>
      {activeView !== "home" && activeView !== "targets" && activeView !== "search" && activeView !== "directions" && <header className="page-header">
        <div><span className="eyebrow">{viewMeta[activeView].eyebrow}</span><h1>{viewMeta[activeView].title}</h1><p>{viewMeta[activeView].description}</p></div>
        <button className="refresh-button" onClick={() => refresh().catch((err) => setError(String(err)))}>同步本地数据</button>
      </header>}

      {error && <div className="error">{error}</div>}

      {activeView === "home" && (
        <DashboardPage
          counts={{ directions: searchTargets.length, candidates: recommendations.length, targets: targetJobs.length, applications: applications.length, waitingBrowser: waitingBrowserCount }}
          directions={searchTargets}
          activeDirectionId={activeDirectionId}
          actions={actionInbox}
          runs={dailyRuns}
          recentJobs={recommendations.slice(0, 5).map(({ job }) => ({ id: job.id, title: job.title, company: job.company_name_raw, city: job.city }))}
          busy={dailyRunBusy}
          refreshedAt={operationalRefreshedAt}
          onNavigate={navigate}
          onStart={(id) => startDailySearch(id).catch(err => setError(String(err)))}
          onOpenAction={(item) => openTodayAction(item).catch(err => setError(String(err)))}
          onRefresh={() => refreshOperationalState().catch(err => setError(String(err)))}
        />
      )}

      {activeView === "directions" && <DirectionsPage
        directions={searchTargets}
        resumes={resumes}
        activeId={activeDirectionId}
        selectedResumeId={selectedResume}
        draft={{
          name: targetName, preferenceText: targetPreferenceText, companyPreferences: targetCompanyPreferences, roles: targetRoles, cities: targetCities, include: targetInclude,
          locked: targetLocked, exclude: targetExclude, aliases: targetRoleAliases,
          suggested: targetSuggested, searchMode: targetSearchMode,
          salaryMin: targetSalaryMin, salaryMax: targetSalaryMax, experience: targetExperience,
          education: targetEducation, industries: targetIndustries, companySizes: targetCompanySizes,
          workModes: targetWorkModes, candidateType: targetCandidateType, jobType: targetJobType,
        }}
        suggestions={directionSuggestions}
        intent={directionIntent}
        preview={searchTermPreview}
        automation={automationPolicies.find(item => item.target_id === activeDirectionId) || null}
        busy={directionBusy || (dailyRunBusy ? "run" : "")}
        onSelect={selectDirection}
        onNew={newDirection}
        onResume={setSelectedResume}
        onDraft={(field, value) => {
          const setters: Record<string, (next: any) => void> = {
            name: setTargetName, preferenceText: setTargetPreferenceText, companyPreferences: setTargetCompanyPreferences, roles: setTargetRoles, cities: setTargetCities, include: setTargetInclude,
            locked: setTargetLocked, exclude: setTargetExclude, aliases: setTargetRoleAliases,
            suggested: setTargetSuggested, searchMode: setTargetSearchMode,
            salaryMin: setTargetSalaryMin, salaryMax: setTargetSalaryMax,
            experience: setTargetExperience, education: setTargetEducation,
            industries: setTargetIndustries, companySizes: setTargetCompanySizes,
            workModes: setTargetWorkModes, candidateType: setTargetCandidateType, jobType: setTargetJobType,
          };
          setters[field]?.(value);
        }}
        onAnalyzeIntent={() => analyzeDirectionIntent().catch(err => setError(String(err)))}
        onSuggest={suggestSearchDirections}
        onAccept={acceptDirectionSuggestion}
        onDismiss={(item) => setDirectionSuggestions(items => items.filter(candidate => candidate !== item))}
        onSave={() => createSearchTarget().catch(err => setError(String(err)))}
        onStart={() => activeDirectionId && startDailySearch(activeDirectionId).then(() => navigate("search")).catch(err => setError(String(err)))}
        onSaveAutomation={(payload) => saveAutomationPolicy(payload).catch(err => setError(String(err)))}
        onRequestNotifications={() => requestLocalNotifications().catch(err => setError(String(err)))}
        onNavigateResume={() => navigate("resume")}
      />}

      {activeView === "targets" && <TargetJobsPage onConfirm={confirmLink} onCheck={checkApplicationLink}
        targets={targetJobs}
        resumes={resumes}
        activeId={activeTargetId}
        workspace={targetWorkspace}
        tab={targetTab}
        busy={targetBusy}
        onSelect={(id) => loadTargetWorkspace(id, "overview").catch((err) => setError(String(err)))}
        onTab={setTargetTab}
        onResume={(resumeId) => updateActiveTarget({ resume_id: resumeId || null }).catch((err) => setError(String(err)))}
        onStatus={(status) => updateActiveTarget({ status }).catch((err) => setError(String(err)))}
        onAnalyze={() => analyzeActiveTarget().catch((err) => setError(String(err)))}
        onSearchInterviews={() => searchActiveTargetInterviews().catch((err) => setError(String(err)))}
        onRefreshEvidence={() => refreshActiveTargetEvidence().catch((err) => setError(String(err)))}
        onPrepare={() => prepareActiveTarget().catch((err) => setError(String(err)))}
        practiceItems={practiceItems}
        debriefs={interviewDebriefs}
        onGeneratePractice={() => generateActivePractice().catch((err) => setError(String(err)))}
        onUpdatePractice={(id, payload) => updateActivePractice(id, payload).catch((err) => setError(String(err)))}
        onSaveDebrief={saveActiveDebrief}
        onNavigateSearch={() => navigate("search")}
        onNavigateProgress={() => openActiveTargetProgress().catch((err) => setError(String(err)))}
        browserTasks={browserTasks}
        onResumeBrowserTask={(id) => resumeBrowserTask(id).catch((err) => setError(String(err)))}
        onNavigateLibrary={() => navigate("library")}
      />}

      {(activeView === "library" || activeView === "resume") && <section className="grid page-enter">
        {activeView === "library" && <div className="panel">
          <h2>导入岗位证据</h2>
          <label>
            资料类型
            <select value={evidenceItemType} onChange={(e: any) => setEvidenceItemType(e.target.value)}>
              <option value="job_post">Job JD</option>
              <option value="interview_exp">Interview or written test</option>
              <option value="user_note">Note</option>
            </select>
          </label>
          <label>
            URL 导入
            <input value={urlToImport} onChange={(e: any) => setUrlToImport(e.target.value)} placeholder="https://..." />
          </label>
          <button onClick={() => importUrl().catch((err) => setError(String(err)))} disabled={!urlToImport.trim()}>
            抓取 URL 并解析
          </button>
          <div className="divider" />
          <label>
            文件导入
            <input type="file" accept=".txt,.md,.markdown,.html,.htm,.pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,.json,.csv" onChange={(e: any) => setFileToImport(e.target.files?.[0] ?? null)} />
          </label>
          <button onClick={() => importFile().catch((err) => setError(String(err)))} disabled={!fileToImport}>
            上传文件并解析
          </button>
          <div className="divider" />
          <label>
            标题
            <input value={evidenceTitle} onChange={(e: any) => setEvidenceTitle(e.target.value)} />
          </label>
          <label>
            原始链接
            <input value={sourceUrl} onChange={(e: any) => setSourceUrl(e.target.value)} placeholder="https://..." />
          </label>
          <label>
            JD 原文
            <textarea value={evidenceText} onChange={(e: any) => setEvidenceText(e.target.value)} />
          </label>
          <button onClick={() => importEvidence().catch((err) => setError(String(err)))} disabled={!evidenceText.trim()}>
            保存证据
          </button>
        </div>}

        {activeView === "resume" && <div className="panel panel-wide resume-workbench">
          <header className="resume-workbench-head">
            <div><span className="eyebrow">从原文到可控求职画像</span><h2>简历体检单</h2><p>系统先识别，最后由你确认。未确认或已否认的信息不会被当作可以直接使用的简历事实。</p></div>
            <div className="resume-stage-track" aria-label="简历处理步骤"><span className={currentResume ? "done" : "active"}>1 导入</span><span className={currentResumeAnalysis ? "done" : ""}>2 检查识别</span><span className={directionSuggestions.length ? "active" : ""}>3 确认方向</span></div>
          </header>

          <div className="resume-workbench-grid">
            <section className="resume-import-sheet">
              <div className="sheet-title"><span>01</span><div><strong>导入一份简历</strong><small>粘贴后会保存原文，并立即生成首轮画像。</small></div></div>
              {resumes.length > 0 && <label>当前查看<select value={selectedResume} onChange={(event) => { const next = resumes.find(item => item.id === event.target.value); setSelectedResume(event.target.value); setResumeAnalysis(null); if (next) { setResumeName(next.name); setResumeText(next.raw_text); } }}><option value="">请选择简历</option>{resumes.map(item => <option key={item.id} value={item.id}>{item.name} · 已确认 {item.facts.filter(fact => fact.status === "confirmed").length} 项 · {new Date(item.updated_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}</option>)}</select><small>同名简历可通过确认数量和更新时间区分；重复保存相同内容不会再新增副本。</small></label>}
              <label>简历名称<input value={resumeName} onChange={(e: any) => setResumeName(e.target.value)} placeholder="例如：2026 后端开发简历" /></label>
              <label>简历原文<textarea value={resumeText} onChange={(e: any) => setResumeText(e.target.value)} placeholder="粘贴完整简历。保存后文本会保留在这里，方便核对。" /></label>
              <button onClick={() => importResume().catch((err) => setError(String(err)))} disabled={!resumeText.trim() || resumeImportBusy}>{resumeImportBusy ? "正在保存并分析…" : "保存并分析简历"}</button>
              {selectedResume && <button className="secondary-button resume-reanalyze" onClick={() => analyzeSelectedResume().catch((err) => setError(String(err)))} disabled={resumeImportBusy}>{resumeImportBusy ? "正在分析…" : "重新分析当前简历"}</button>}
              {resumeSavedNotice && <p className="resume-success">✓ {resumeSavedNotice}</p>}
              <p className="resume-privacy-note">没有配置 AI Key 时使用本地规则；配置且授权后才会把简历发给你选择的模型厂商增强分析。</p>
            </section>

            <section className="resume-analysis-sheet">
              <div className="sheet-title"><span>02</span><div><strong>检查系统识别结果</strong><small>“推测”只代表系统识别到，点击确认后才成为可靠事实。</small></div></div>
              {currentResumeAnalysis ? <>
                <div className="analysis-summary"><div><span>{currentResumeAnalysis.ai_enhanced ? "AI 增强分析" : "本地首轮分析"}</span><strong>{currentResumeAnalysis.resume.name}</strong></div><p>{currentResumeAnalysis.summary}</p></div>
                <div className="analysis-clusters">
                  <div><span>识别技能</span><p>{currentResumeAnalysis.skills.length ? currentResumeAnalysis.skills.join(" · ") : "暂未识别，请在下方手动补充。"}</p></div>
                  <div><span>教育线索</span><p>{currentResumeAnalysis.education.length ? currentResumeAnalysis.education.join(" · ") : "暂未识别"}</p></div>
                  <div><span>候选方向</span><p>{currentResumeAnalysis.direction_candidates.length ? currentResumeAnalysis.direction_candidates.join(" · ") : "保存后可结合技能继续生成"}</p></div>
                </div>
                {currentResumeAnalysis.experience_groups.length > 0 && <section className="experience-groups">
                  <header><strong>经历按归属合并</strong><small>同一公司、实习或项目只生成一个确认项</small></header>
                  {currentResumeAnalysis.experience_groups.map((group, index) => <article key={`${group.title}-${index}`}>
                    <div><span>{group.kind === "project" ? "项目" : group.kind === "internship" ? "实习" : group.kind === "campus" ? "校园" : "经历"}</span><strong>{group.title}</strong>{group.period && <small>{group.period}</small>}</div>
                    <ul>{group.highlights.map((highlight, itemIndex) => <li key={itemIndex}>{highlight}</li>)}</ul>
                  </article>)}
                </section>}
                <div className="recognized-facts">
                  <header><strong>待你确认的事实</strong><small>{pendingResumeFacts.length} 项待确认</small></header>
                  {pendingResumeFacts.map(fact => <article key={fact.id} className={fact.status}>
                    <div><span>{factTypeLabel(fact.fact_type)}</span><strong>{fact.value}</strong><small>系统推测</small></div>
                    <div><button className="secondary-button" disabled={fact.status === "confirmed"} onClick={() => updateRecognizedFact(fact, "confirmed").catch(err => setError(String(err)))}>确认</button><button className="text-button" disabled={fact.status === "denied"} onClick={() => updateRecognizedFact(fact, "denied").catch(err => setError(String(err)))}>不准确</button></div>
                  </article>)}
                  {!pendingResumeFacts.length && <p className="review-complete">✓ 待确认项已处理完。确认过和标记不使用的内容收在下方。</p>}
                </div>
                {reviewedResumeFacts.length > 0 && <details className="reviewed-facts">
                  <summary><span><strong>已处理的事实</strong><small>{reviewedResumeFacts.filter(item => item.status === "confirmed").length} 项已确认 · {reviewedResumeFacts.filter(item => item.status === "denied").length} 项不使用</small></span><em>展开查看</em></summary>
                  <div>{reviewedResumeFacts.map(fact => <article key={fact.id} className={fact.status}><div><span>{factTypeLabel(fact.fact_type)}</span><strong>{fact.value}</strong><small>{fact.status === "confirmed" ? "已确认" : "不使用"}</small></div><div><button className="text-button" onClick={() => updateRecognizedFact(fact, fact.status === "confirmed" ? "denied" : "confirmed").catch(err => setError(String(err)))}>{fact.status === "confirmed" ? "改为不使用" : "恢复并确认"}</button></div></article>)}</div>
                </details>}
                <div className="direction-handoff"><div><span>03</span><p><strong>下一步：确认求职方向</strong>已准备 {directionSuggestions.length || currentResumeAnalysis.direction_candidates.length} 个候选方向或关键词，进入方向页后可以逐项接受或修改。</p></div><button onClick={() => navigate("directions")}>查看候选方向 →</button></div>
              </> : <div className="analysis-empty"><strong>保存后，结果会留在这里</strong><p>你会看到技能、学历、经历线索、候选岗位方向，以及每条事实的确认按钮。</p></div>}

              <details className="manual-fact-editor"><summary>手动补充或修正一项事实</summary><div className="filter-grid"><select value={factType} onChange={(e: any) => setFactType(e.target.value)}><option value="skill">技能</option><option value="experience">经历</option><option value="education">教育</option></select><input value={factValue} onChange={(e: any) => setFactValue(e.target.value)} placeholder="例如：FastAPI" /><select value={factStatus} onChange={(e: any) => setFactStatus(e.target.value)}><option value="confirmed">确认可用</option><option value="inferred">暂待确认</option><option value="denied">明确不使用</option></select><input value={factNote} onChange={(e: any) => setFactNote(e.target.value)} placeholder="可选说明" /><button className="secondary-button" onClick={() => saveResumeFact().catch((err) => setError(String(err)))} disabled={!selectedResume || !factValue.trim()}>保存事实</button></div></details>

              {selectedResume && <details className="resume-maintenance"><summary>版本与删除</summary><div className="button-row"><button className="secondary-button" onClick={() => loadResumeVersions().catch((err) => setError(String(err)))}>查看版本</button><button className="secondary-button" onClick={() => loadResumeVersionDiff().catch((err) => setError(String(err)))}>比较最近版本</button><button className="secondary-button danger-button" disabled={resumeDeleteBusy} onClick={() => deleteSelectedResume().catch((err) => setError(String(err)))}>{resumeDeleteBusy ? "正在删除…" : "删除当前简历"}</button></div>{resumeVersions.map(version => <p className="muted compact-item" key={version.id}>{version.created_at} · {version.summary} · {version.facts.length} 项事实</p>)}</details>}
            </section>
          </div>
        </div>}
      </section>}

      {activeView === "library" && <section className="panel page-enter">
        <h2>我的求职偏好</h2>
        <div className="filter-grid">
          <select value={memoryType} onChange={(e: any) => setMemoryType(e.target.value)}>
            <option value="preference">Preference</option>
            <option value="constraint">Constraint</option>
            <option value="fact">Fact</option>
            <option value="strategy">Strategy</option>
            <option value="note">Note</option>
          </select>
          <input value={memoryKey} onChange={(e: any) => setMemoryKey(e.target.value)} placeholder="key, e.g. target_city" />
          <input value={memoryValue} onChange={(e: any) => setMemoryValue(e.target.value)} placeholder="value" />
          <input value={memoryNote} onChange={(e: any) => setMemoryNote(e.target.value)} placeholder="note" />
          <button className="secondary-button" onClick={() => saveMemoryItem().catch((err) => setError(String(err)))} disabled={!memoryKey.trim() || !memoryValue.trim()}>
            Save memory
          </button>
        </div>
        {memoryItems.map((item) => (
          <article className="item compact-item" key={item.id}>
            <h3>{item.key}</h3>
            <p className="muted">
              {item.memory_type} / {item.status} / {item.value}
            </p>
            {item.note && <p>{item.note}</p>}
            <button className="secondary-button" onClick={() => archiveMemoryItem(item.id).catch((err) => setError(String(err)))}>
              Archive
            </button>
          </article>
        ))}
      </section>}

      {activeView === "search" && searchMode !== "import" && <JobDiscoveryPage key={activeDirectionId} runs={dailyRuns} onBatchDone={() => refresh()} onConfirm={confirmLink} onCheck={checkApplicationLink}
        jobs={jobs}
        searchLibrary={searchJobLibrary}
        recommendations={recommendations}
        recommendationSummary={recommendationSummary}
        learnedFeedbackCount={learnedFeedbackCount}
        targetJobs={targetJobs}
        targets={searchTargets}
        activeDirectionId={activeDirectionId}
        companies={targetCompanies}
        plans={searchPlans}
        browserTasks={browserTasks}
        pairing={browserPairing}
        pairingStatus={browserPairingStatus}
        busy={dailyRunBusy || searchPlans.some(plan => plan.status === "running")}
        discoveringCompanies={companyDiscoveryBusy}
        clearing={jobsClearing}
        onStartDaily={startDailySearch}
        onRefreshCompanyJobs={refreshCompanyJobs}
        onDiscoverCompanies={discoverTargetCompanies}
        onPair={createBrowserPairing}
        onClearJobs={clearAllJobData}
        onDisconnect={disconnectBrowserPairing}
        onResumeTask={resumeBrowserTask}
        onReview={updateJobReview}
        onTarget={addJobToTargets}
        onVersions={loadJobVersions}
        onDirections={() => navigate("directions")}
        onAdvancedImport={() => setSearchMode("import")}
      />}

      {activeView === "search" && searchMode === "import" && <section className="panel page-enter">
        <div className="section-heading"><div><span className="eyebrow">高级导入</span><h2>批量采集任务</h2></div><button className="secondary-button" onClick={() => setSearchMode("agent")}>← 返回搜集向导</button></div>
        <div className="row">
          <label>
            任务名称
            <input value={taskName} onChange={(e: any) => setTaskName(e.target.value)} />
          </label>
          <label>
            Source mode
            <select value={taskSourceMode} onChange={(e: any) => setTaskSourceMode(e.target.value)}>
              <option value="url">Generic web page</option>
              <option value="job_board">Job board URL</option>
              <option value="interview_source">Interview source URL</option>
              <option value="article">Article URL</option>
            </select>
          </label>
          <label className="wide-field">
            URL 列表，每行一个
            <textarea value={taskUrls} onChange={(e: any) => setTaskUrls(e.target.value)} placeholder="https://company.example/jobs/1&#10;https://company.example/jobs/2" />
          </label>
          <button onClick={() => createUrlTask().catch((err) => setError(String(err)))} disabled={!taskUrls.trim()}>
            创建并执行任务
          </button>
        </div>
        <div className="divider" />
        <h3>Company career discovery</h3>
        <div className="row">
          <label>
            Task name
            <input value={careerTaskName} onChange={(e: any) => setCareerTaskName(e.target.value)} />
          </label>
          <label className="wide-field">
            Career entry URLs
            <textarea value={careerStartUrls} onChange={(e: any) => setCareerStartUrls(e.target.value)} placeholder="https://company.example/careers&#10;https://company.example/jobs" />
          </label>
          <button onClick={() => createCareerTask().catch((err) => setError(String(err)))} disabled={!careerStartUrls.trim()}>
            Discover jobs
          </button>
        </div>
        <div className="row compact-row">
          <label>
            Keywords
            <input value={careerKeywords} onChange={(e: any) => setCareerKeywords(e.target.value)} placeholder="job,career,backend,engineer" />
          </label>
          <label>
            Max pages
            <input type="number" min="1" max="100" value={careerMaxPages} onChange={(e: any) => setCareerMaxPages(Number(e.target.value))} />
          </label>
          <label>
            Rate limit seconds
            <input type="number" min="0" max="30" step="0.5" value={careerRateLimit} onChange={(e: any) => setCareerRateLimit(Number(e.target.value))} />
          </label>
        </div>
        <div className="divider" />
        <h3>Job board listing discovery</h3>
        <div className="row">
          <label>
            Task name
            <input value={jobBoardSearchTaskName} onChange={(e: any) => setJobBoardSearchTaskName(e.target.value)} />
          </label>
          <label className="wide-field">
            Public listing/search URLs
            <textarea value={jobBoardSearchUrls} onChange={(e: any) => setJobBoardSearchUrls(e.target.value)} placeholder="https://jobs.example.com/search?keyword=backend&#10;https://jobs.example.com/list" />
          </label>
          <button onClick={() => createJobBoardSearchTask().catch((err) => setError(String(err)))} disabled={!jobBoardSearchUrls.trim()}>
            Discover listing jobs
          </button>
        </div>
        <div className="row compact-row">
          <label>
            Keywords
            <input value={jobBoardSearchKeywords} onChange={(e: any) => setJobBoardSearchKeywords(e.target.value)} placeholder="backend,engineer,java,intern" />
          </label>
          <label>
            Max results
            <input type="number" min="1" max="100" value={jobBoardSearchMaxResults} onChange={(e: any) => setJobBoardSearchMaxResults(Number(e.target.value))} />
          </label>
          <label>
            Rate limit seconds
            <input type="number" min="0" max="30" step="0.5" value={jobBoardSearchRateLimit} onChange={(e: any) => setJobBoardSearchRateLimit(Number(e.target.value))} />
          </label>
        </div>
        <div className="task-list">
          <button className="secondary-button" onClick={() => recoverUnfinishedTasks().catch((err) => setError(String(err)))}>
            Recover unfinished tasks
          </button>
          {tasks.map((task) => (
            <button className="secondary-button" key={task.id} onClick={() => loadTask(task.id).catch((err) => setError(String(err)))}>
              {task.name} · {task.status} · {task.imported_count}/{task.found_count}
            </button>
          ))}
        </div>
        {selectedTask && (
          <div className="task-detail">
            <h3>{selectedTask.name}</h3>
            <button className="secondary-button" onClick={() => rerunTask(selectedTask.id).catch((err) => setError(String(err)))} disabled={selectedTask.status === "running"}>
              Rerun unfinished
            </button>
            <p>{selectedTask.status} · imported {selectedTask.imported_count} · parsed jobs {selectedTask.parsed_job_count}</p>
            {selectedTask.errors.length > 0 && <pre>{selectedTask.errors.join("\n")}</pre>}
            {selectedTask.items?.map((item) => (
              <article className="item" key={item.id}>
                <p>{item.status} · {item.source_url}</p>
                {item.job_post_id && <p className="muted">job: {item.job_post_id}</p>}
                {item.error && <p className="error-text">{item.error}</p>}
              </article>
            ))}
          </div>
        )}
      </section>}

      {activeView === "resume" && <section className="panel page-enter">
        <h2>匹配分析</h2>
        <div className="row">
          <label>
            简历
            <select value={selectedResume} onChange={(e: any) => setSelectedResume(e.target.value)}>
              <option value="">请选择</option>
              {resumes.map((resume) => (
                <option key={resume.id} value={resume.id}>
                  {resume.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            岗位
            <select value={selectedJob} onChange={(e: any) => setSelectedJob(e.target.value)}>
              <option value="">请选择</option>
              {jobs.map((job) => (
                <option key={job.id} value={job.id}>
                  {job.title}
                </option>
              ))}
            </select>
          </label>
          <label>
            Interview scope
            <select value={prepScope} onChange={(e: any) => setPrepScope(e.target.value)}>
              <option value="strict">Same company/role</option>
              <option value="broad_role">Same role/skills</option>
              <option value="all">All relevant evidence</option>
            </select>
          </label>
          <button onClick={() => analyze().catch((err) => setError(String(err)))} disabled={!selectedResume || !selectedJob}>
            生成 Gap Report
          </button>
          <button onClick={() => generatePreparation().catch((err) => setError(String(err)))} disabled={!selectedResume || !selectedJob}>
            生成准备建议
          </button>
        </div>
      </section>}

      {activeView === "apply" && <div className="application-page page-enter">
        <header className="application-handoff">
          <div><span className="eyebrow">求职进度</span><h1>{applicationContextJob?.title || "选择一个重点岗位"}</h1><p>{[applicationContextJob?.company_name_raw, applicationContextJob?.city, applicationContextResume?.name].filter(Boolean).join(" · ") || "这里仅显示你主动加入重点岗位的机会。"}</p></div>
          {applicationContextJob && <ApplicationLinks job={applicationContextJob} onConfirm={confirmLink} onCheck={checkApplicationLink} />}
        </header>
        <section className="application-job-picker"><header><strong>正在推进</strong><button className="text-button" onClick={() => navigate("targets")}>管理重点岗位</button></header>{applicationTargetJobs.length ? <div>{applicationTargetJobs.map(target => <button className={target.job_post_id === selectedJob ? "active" : ""} key={target.id} onClick={() => selectApplicationJob(target.job_post_id).catch((err) => setError(String(err)))}><span>{target.job.company_name_raw || "公司待确认"}</span><strong>{target.job.title}</strong><small>{target.job.city || "地点待确认"} · {targetStatusLabel(target.status)}</small></button>)}</div> : <div className="application-job-picker-empty"><span>还没有重点岗位</span><button onClick={() => navigate("search")}>去岗位推荐选择</button></div>}</section>
        {applicationContextJob && <div className="application-track" aria-label="投递推进阶段">
          {["draft", "ready", "applied", "written_test", "interview", "offer"].map((status, index) => <div className={applicationStageRank(applicationStage) >= index ? "done" : ""} key={status}><span>{applicationStageRank(applicationStage) > index ? "✓" : index + 1}</span><strong>{applicationStageName(status)}</strong></div>)}
        </div>}
      <section className="grid application-grid">
        <div className="panel">
          <span className="eyebrow">投递记录</span><h2>{selectedApplication ? "更新进度" : "建立投递记录"}</h2>
          <div className="row application-row">
            <label>
              阶段
              <select value={applicationStatus} onChange={(e: any) => setApplicationStatus(e.target.value)}>
                <option value="draft">准备材料</option><option value="ready">材料就绪</option><option value="applied">已投递</option><option value="written_test">笔试中</option><option value="interview">面试中</option><option value="offer">已获 Offer</option><option value="rejected">未通过</option><option value="withdrawn">已放弃</option>
              </select>
            </label>
            <label className="wide-field">
              备注
              <textarea value={applicationNotes} onChange={(e: any) => setApplicationNotes(e.target.value)} placeholder="渠道、联系人、截止时间等" />
            </label>
            <button onClick={() => (selectedApplication ? updateApplicationRecord() : createApplicationRecord()).catch((err) => setError(String(err)))} disabled={!selectedJob}>
              {selectedApplication ? "保存" : "建立记录"}
            </button>
          </div>
          <div className="task-list">
            {applications.map((item) => {
              const job = jobs.find((candidate) => candidate.id === item.job_post_id);
              return (
                <button className="secondary-button" key={item.id} onClick={() => loadApplicationRecord(item.id).catch((err) => setError(String(err)))}>
                  {(job?.title ?? item.job_post_id).slice(0, 42)} · {item.status}
                </button>
              );
            })}
          </div>
        </div>

        <div className="panel">
          <span className="eyebrow">下一步</span><h2>材料与人工投递</h2>
          {selectedApplication ? (
            <div>
              <p className="muted">
                {selectedApplication.status} · job {selectedApplication.job_post_id}
              </p>
              <div className="button-row">
                <button className="secondary-button" onClick={() => updateApplicationRecord().catch((err) => setError(String(err)))}>
                  保存阶段和备注
                </button>
                <button onClick={() => generateApplicationMaterials().catch((err) => setError(String(err)))}>
                  整理投递材料
                </button>
                <button className="secondary-button" onClick={() => generateBrowserAssist().catch((err) => setError(String(err)))}>
                  准备浏览器填写提示
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("markdown").catch((err) => setError(String(err)))}>
                  导出 Markdown 简历
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("html").catch((err) => setError(String(err)))}>
                  导出 HTML 简历
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("latex").catch((err) => setError(String(err)))}>
                  导出 LaTeX 简历
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("pdf").catch((err) => setError(String(err)))}>
                  导出 PDF 简历
                </button>
                <button className="secondary-button" onClick={() => generateResumeOptimization().catch((err) => setError(String(err)))}>
                  生成简历优化建议
                </button>
                {!applicationContextJob && selectedApplication.source_url && (
                  <a className="link-button" href={selectedApplication.source_url} target="_blank" rel="noreferrer">
                    打开原岗位
                  </a>
                )}
              </div>
              <div className="report-block">
                <h3>行动与时间提醒</h3>
                <div className="filter-grid">
                  <select value={eventType} onChange={(e: any) => setEventType(e.target.value)}>
                    <option value="deadline">截止时间</option>
                    <option value="open_source">核对岗位</option>
                    <option value="submit">人工投递</option>
                    <option value="written_test">笔试</option>
                    <option value="interview">面试</option>
                    <option value="follow_up">跟进</option>
                    <option value="note">备注</option>
                    <option value="todo">待办</option>
                  </select>
                  <input value={eventTitle} onChange={(e: any) => setEventTitle(e.target.value)} placeholder="下一步要做什么" />
                  <input value={eventDueAt} onChange={(e: any) => setEventDueAt(e.target.value)} placeholder="时间，如 2026-08-01T20:00:00+08:00" />
                  <input value={eventNote} onChange={(e: any) => setEventNote(e.target.value)} placeholder="补充说明" />
                  <button className="secondary-button" onClick={() => createApplicationEvent().catch((err) => setError(String(err)))} disabled={!eventTitle.trim()}>
                    加入行动清单
                  </button>
                </div>
                {applicationEvents.map((item) => (
                  <article className="item compact-item" key={item.id}>
                    <h3>{item.title}</h3>
                    <p className="muted">
                      {item.event_type} · {item.status}{item.due_at ? ` · due ${item.due_at}` : ""}
                    </p>
                    {item.note && <p>{item.note}</p>}
                    <div className="button-row">
                      {item.status !== "done" && (
                        <button className="secondary-button" onClick={() => updateApplicationEventStatus(item.id, "done").catch((err) => setError(String(err)))}>
                          标记完成
                        </button>
                      )}
                      {item.status === "done" && (
                        <button className="secondary-button" onClick={() => updateApplicationEventStatus(item.id, "todo").catch((err) => setError(String(err)))}>
                          重新打开
                        </button>
                      )}
                      {item.source_url && (
                        <a className="link-button" href={item.source_url} target="_blank" rel="noreferrer">
                          打开相关页面
                        </a>
                      )}
                    </div>
                  </article>
                ))}
              </div>
              {browserAssist && (
                <div className="report-block">
                  <h3>浏览器填写提示</h3>
                  <p className="muted">只整理人工填写所需信息，不会自动提交或替你发送消息。</p>
                  {browserAssist.source_url && (
                    <a className="link-button" href={browserAssist.source_url} target="_blank" rel="noreferrer">
                      打开原岗位
                    </a>
                  )}
                  <ReportBlock title="人工操作步骤" items={browserAssist.manual_steps} />
                  <ReportBlock title="安全边界" items={browserAssist.safety_guardrails} />
                  <pre>{browserAssist.prefill_notes}</pre>
                </div>
              )}
              {"checklist" in selectedApplication.materials && selectedApplication.materials.checklist && (
                <ReportBlock title="Checklist" items={selectedApplication.materials.checklist} />
              )}
              {"confirmed_facts" in selectedApplication.materials && selectedApplication.materials.confirmed_facts && selectedApplication.materials.confirmed_facts.length > 0 && (
                <ReportBlock title="Confirmed facts" items={selectedApplication.materials.confirmed_facts.map((fact) => `${fact.fact_type}: ${fact.value}`)} />
              )}
              {"do_not_claim" in selectedApplication.materials && selectedApplication.materials.do_not_claim && selectedApplication.materials.do_not_claim.length > 0 && (
                <ReportBlock title="Do not claim" items={selectedApplication.materials.do_not_claim} />
              )}
              {"user_memory" in selectedApplication.materials && selectedApplication.materials.user_memory && selectedApplication.materials.user_memory.length > 0 && (
                <ReportBlock title="Local memory" items={selectedApplication.materials.user_memory.map((item) => `${item.memory_type}: ${item.key} = ${item.value}`)} />
              )}
              {"skill_gaps" in selectedApplication.materials && selectedApplication.materials.skill_gaps && (
                <ReportBlock title="Skill gaps" items={selectedApplication.materials.skill_gaps} />
              )}
              {"evidence_gaps" in selectedApplication.materials && selectedApplication.materials.evidence_gaps && (
                <ReportBlock title="Evidence gaps" items={selectedApplication.materials.evidence_gaps} />
              )}
              {resumeExport && (
                <div className="report-block">
                  <h3>Resume Draft Export</h3>
                  <p className="muted">{resumeExport.format} · {resumeExport.content_path}</p>
                  <pre>{resumeExport.content_text}</pre>
                </div>
              )}
              {resumeOptimization && (
                <div className="report-block">
                  <h3>Resume Optimization</h3>
                  <p className="muted">No-fabrication guardrail: direct edits require confirmed facts.</p>
                  <ReportBlock
                    title="Direct edits"
                    items={resumeOptimization.direct_edits.map((item) => `${item.section} · ${item.action} · ${item.text} · ${item.reason}`)}
                  />
                  <div className="report-block">
                    <h3>Needs confirmation</h3>
                    {resumeOptimization.needs_confirmation.map((item, index) => (
                      <article className="item compact-item" key={`${item.section}-${item.text}-${index}`}>
                        <p>
                          {item.section} / {item.action} / {item.text} / {item.reason}
                        </p>
                        <button className="secondary-button" onClick={() => applyResumeOptimizationItem(index).catch((err) => setError(String(err)))}>
                          Confirm and add fact
                        </button>
                      </article>
                    ))}
                  </div>
                  <ReportBlock
                    title="Forbidden claims"
                    items={resumeOptimization.forbidden_claims.map((item) => `${item.section} · ${item.action} · ${item.text} · ${item.reason}`)}
                  />
                </div>
              )}
            </div>
          ) : (
            <div className="application-empty"><strong>先建立当前岗位的投递记录</strong><p>系统会沿用重点岗位中选择的简历，并把材料、提醒和后续面试记录绑定到这份岗位。</p></div>
          )}
        </div>
      </section></div>}

      {(activeView === "prepare" || activeView === "settings") && <section className="grid page-enter">
        {activeView === "prepare" && <div className="panel">
          <h2>证据检索</h2>
          <label>
            问题或关键词
            <input value={searchQuery} onChange={(e: any) => setSearchQuery(e.target.value)} placeholder="Redis MySQL 面试风险" />
          </label>
          <label>
            检索范围
            <select value={interviewsOnly ? "interviews" : "all"} onChange={event => {
              setInterviewsOnly(event.target.value === "interviews");
              setSearchResult(null);
            }}>
              <option value="all">全部资料（沿用检索设置）</option>
              <option value="interviews">仅已导入面经（本地关键词检索）</option>
            </select>
          </label>
          <button onClick={() => searchEvidence().catch((err) => setError(String(err)))} disabled={!searchQuery.trim()}>
            检索本地证据
          </button>
          {searchResult && (
            <div className="search-result">
              <pre>{searchResult.answer}</pre>
              {searchResult.citations.map((citation) => (
                <article key={citation.chunk_id} className="item">
                  <h3>{citation.title}</h3>
                  <p>score: {citation.score} · credibility: {citation.credibility}</p>
                  {citation.source_url && <a href={citation.source_url} target="_blank" rel="noreferrer">Source link</a>}
                  {citation.snapshot_path && <p className="muted">snapshot: {citation.snapshot_path}</p>}
                </article>
              ))}
            </div>
          )}
        </div>}

        {activeView === "settings" && <div className="panel panel-wide">
          <div className="settings-section-nav" role="tablist" aria-label="设置类别">
            <button className={settingsMode === "ai" ? "active" : ""} onClick={() => setSettingsMode("ai")}><strong>AI 服务</strong><small>厂商、密钥与数据授权</small></button>
            <button className={settingsMode === "capabilities" ? "active" : ""} onClick={() => setSettingsMode("capabilities")}><strong>数据能力</strong><small>搜索、网页与文件支持</small></button>
            <button className={settingsMode === "retrieval" ? "active" : ""} onClick={() => setSettingsMode("retrieval")}><strong>检索与来源</strong><small>本地索引与可信度</small></button>
          </div>

          {settingsMode === "capabilities" && <>
          <div className="section-heading settings-intro">
            <div><span className="eyebrow">当前环境</span><h2>数据能力</h2><p className="muted">这里显示系统现在能读取哪些资料。大多数功能已经可以直接使用。</p></div>
            <div className="capability-summary"><strong>{connectors.filter((item) => item.available).length}</strong><span>/ {connectors.length} 项可用</span></div>
          </div>

          <div className="capability-groups">
            {connectorGroups.map((group) => {
              const groupItems = group.names.map((name) => connectors.find((item) => item.name === name)).filter(Boolean) as ConnectorInfo[];
              return (
                <section className="capability-group" key={group.title}>
                  <header><div><h3>{group.title}</h3><p>{group.note}</p></div><span>{groupItems.filter((item) => item.available).length}/{groupItems.length}</span></header>
                  <div className="capability-list">
                    {groupItems.map((connector) => {
                      const copy = connectorCopy[connector.name] ?? { label: connector.name, description: "本地数据读取能力。" };
                      return (
                        <div className={`capability-item ${connector.available ? "is-ready" : "needs-setup"}`} key={connector.name}>
                          <span className="capability-dot" aria-hidden="true" />
                          <div><strong>{copy.label}</strong><p>{copy.description}</p>{!connector.available && <small>{copy.fix ?? "需要补充本地依赖后才能使用。"}</small>}</div>
                          <span className="capability-state">{connector.available ? "可用" : "待安装"}</span>
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </div>

          <details className="technical-disclosure">
            <summary>查看技术信息</summary>
            <p>这些名称用于开发和排查问题，日常使用时不需要关注。</p>
            {connectors.map((connector) => (
              <code key={connector.name}>{connector.name} · {connector.risk_level} · {connector.available ? "available" : "missing dependencies"}{connector.details ? ` · ${connector.details}` : ""}</code>
            ))}
          </details>
          </>}

          {settingsMode === "retrieval" && <div className="settings-block settings-mode-content">
          <h3>来源可信度</h3>
          <p className="muted">控制不同来源在匹配和准备建议中的参考权重。通常保持默认即可。</p>
          {credibility && Object.entries(sourceTypeWeights).map(([key, value]) => (
            <label key={key}>
              {sourceTypeLabels[key] ?? key}
              <input
                type="number"
                min="0"
                max="1"
                step="0.01"
                value={value}
                onChange={(e: any) => setSourceTypeWeights((previous) => ({ ...previous, [key]: Number(e.target.value) }))}
              />
            </label>
          ))}
          {credibility && (
            <button onClick={() => saveCredibilityWeights().catch((err) => setError(String(err)))}>
              保存来源权重
            </button>
          )}
          </div>}
          {settingsMode === "ai" && modelSettingsDraft && (
            <div className="settings-mode-content ai-service-block">
              <div className="section-heading">
                <div><span className="eyebrow">BYOK · 自带密钥</span><h3>AI 服务</h3><p className="muted">项目没有中转服务器。你的电脑会直接连接所选模型厂商。</p></div>
                <span className={`connection-chip ${modelSettingsDraft.api_key_configured || selectedProviderPreset?.requires_api_key === false ? "connected" : ""}`}>
                  {modelSettingsDraft.api_key_configured ? `已保存 ${modelSettingsDraft.api_key_masked ?? "密钥"}` : selectedProviderPreset?.requires_api_key === false ? "本地服务" : "尚未配置"}
                </span>
              </div>

              <div className="privacy-ledger">
                <div><span>密钥保存位置</span><strong>仅当前电脑</strong><p>{modelSettingsDraft.secret_storage === "system_keyring" ? "保存在操作系统钥匙串中。" : modelSettingsDraft.secret_storage === "protected_local_file" ? "保存在仅当前用户可读的本地文件中。" : "保存后不会写入项目数据库或发送给本项目作者。"}</p></div>
                <div><span>内容处理位置</span><strong>{selectedProviderPreset?.region === "local" ? "当前电脑" : "模型厂商"}</strong><p>{selectedProviderPreset?.region === "local" ? "模型和求职资料都不离开本机。" : "启用具体授权后，相关资料会直接发送给你选择的模型厂商。"}</p></div>
              </div>

              <div className="ai-config-grid">
                <label>
                  模型服务商
                  <select value={modelSettingsDraft.provider} onChange={(e: any) => selectModelProvider(e.target.value)}>
                    <optgroup label="中国大陆">
                      {providerPresets.filter((item) => item.region === "mainland").map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                    </optgroup>
                    <optgroup label="海外服务">
                      {providerPresets.filter((item) => item.region === "global").map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                    </optgroup>
                    <optgroup label="本地与自定义">
                      {providerPresets.filter((item) => item.region === "local" || item.region === "custom").map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                    </optgroup>
                  </select>
                  {selectedProviderPreset && <small>{selectedProviderPreset.description}</small>}
                </label>
                <label>
                  模型名称
                  <input value={modelSettingsDraft.model} onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, model: e.target.value })} placeholder="填写模型 ID" />
                  <small>已填入推荐值，也可以按厂商文档修改。</small>
                </label>
              </div>

              {selectedProviderPreset?.requires_api_key !== false && (
                <label className="api-key-field">
                  API Key
                  <div className="secret-input-row">
                    <input type="password" autoComplete="off" value={apiKeyDraft} onChange={(e: any) => setApiKeyDraft(e.target.value)} placeholder={modelSettingsDraft.api_key_configured ? "已保存；留空表示不修改" : "粘贴 API Key"} />
                    {selectedProviderPreset?.console_url && <a className="link-button" href={selectedProviderPreset.console_url} target="_blank" rel="noreferrer">获取 Key</a>}
                  </div>
                  <small>密钥只交给本机后端保存，页面刷新后不会再次读取明文。</small>
                </label>
              )}

              {selectedProviderPreset?.region !== "local" && (
                <fieldset className="data-permissions">
                  <legend>允许发送给模型厂商的内容</legend>
                  <label className="checkbox-row"><input type="checkbox" checked={modelSettingsDraft.allow_remote_resume} onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, local_only: false, allow_remote_resume: e.target.checked })} />简历内容，用于匹配分析和措辞建议</label>
                  <label className="checkbox-row"><input type="checkbox" checked={modelSettingsDraft.allow_remote_evidence} onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, local_only: false, allow_remote_evidence: e.target.checked })} />岗位、面经和笔记，用于检索与准备建议</label>
                  <p>未勾选的资料不会发送。连接测试只发送“只回复 OK”，不包含任何求职数据。</p>
                </fieldset>
              )}

              <details className="technical-disclosure ai-advanced">
                <summary>高级连接设置</summary>
                <label>服务地址<input value={modelSettingsDraft.base_url} onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, base_url: e.target.value })} /></label>
                <label>向量模型<input value={modelSettingsDraft.embedding_model} onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, embedding_model: e.target.value })} /></label>
              </details>

              <div className="button-row ai-actions">
                <button onClick={() => saveModelSettings().catch((err) => setError(String(err)))}>保存配置</button>
                <button className="secondary-button" onClick={() => saveAndTestModelSettings().catch((err) => setError(String(err)))} disabled={selectedProviderPreset?.requires_api_key !== false && !apiKeyDraft.trim() && !modelSettingsDraft.api_key_configured}>保存并测试连接</button>
                {modelSettingsDraft.api_key_configured && <button className="secondary-button danger-button" onClick={() => deleteSavedApiKey().catch((err) => setError(String(err)))}>删除密钥</button>}
              </div>
              {modelConnectionTest && <p className="connection-result"><span className="status-dot" />{modelConnectionTest.message} · {modelConnectionTest.model} · {modelConnectionTest.latency_ms} ms</p>}
            </div>
          )}
          {settingsMode === "retrieval" && ragSettingsDraft && (
            <div className="settings-block">
              <h3>本地检索索引</h3>
              <label>
                检索方式
                <select
                  value={ragSettingsDraft.retriever}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && {
                    ...previous,
                    retriever: e.target.value,
                    vector_store: e.target.value === "lexical" ? "none" : (previous.vector_store === "none" ? "sqlite" : previous.vector_store),
                    embedding_provider: e.target.value === "lexical" ? "none" : (previous.embedding_provider === "none" ? "local_hash" : previous.embedding_provider),
                  })}
                >
                  <option value="lexical">关键词检索</option>
                  <option value="hybrid">混合检索</option>
                  <option value="vector">向量检索</option>
                </select>
              </label>
              <label>
                向量存储
                <select
                  value={ragSettingsDraft.vector_store}
                  disabled={ragSettingsDraft.retriever === "lexical"}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, vector_store: e.target.value })}
                >
                  <option value="none">不使用</option>
                  <option value="sqlite">本机 SQLite</option>
                  <option value="qdrant">Qdrant</option>
                  <option value="chroma">Chroma</option>
                </select>
              </label>
              <label>
                向量服务
                <select
                  value={ragSettingsDraft.embedding_provider}
                  disabled={ragSettingsDraft.retriever === "lexical"}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, embedding_provider: e.target.value })}
                >
                  <option value="none">不使用</option>
                  <option value="local_hash">本机轻量索引</option>
                  <option value="ollama">Ollama</option>
                  <option value="lmstudio">LM Studio</option>
                  <option value="openai_compatible">OpenAI Compatible</option>
                </select>
              </label>
              <label>
                向量模型
                <input
                  value={ragSettingsDraft.embedding_model ?? ""}
                  disabled={ragSettingsDraft.retriever === "lexical"}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, embedding_model: e.target.value })}
                />
              </label>
              <label>
                最多返回条数
                <input
                  type="number"
                  min="1"
                  max="50"
                  value={ragSettingsDraft.top_k}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, top_k: Number(e.target.value) })}
                />
              </label>
              <label>
                最低相关度
                <input
                  type="number"
                  min="0"
                  max="1"
                  step="0.01"
                  value={ragSettingsDraft.min_score}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, min_score: Number(e.target.value) })}
                />
              </label>
              <div className="button-row">
                <button onClick={() => saveRagSettings().catch((err) => setError(String(err)))}>
                  保存检索设置
                </button>
                <button className="secondary-button" onClick={() => rebuildRagIndex().catch((err) => setError(String(err)))}>
                  重建索引
                </button>
              </div>
              {ragStatus && (
                <p className="muted">
                  索引状态：{ragStatus.index.status} · {ragStatus.index.chunk_count} 个资料片段 · {ragStatus.index.retriever}
                  {"indexed_chunk_count" in ragStatus.index.metadata && <> · 已索引 {String(ragStatus.index.metadata.indexed_chunk_count)}</>}
                </p>
              )}
            </div>
          )}
        </div>}
      </section>}

      {activeView === "library" && <section className="grid page-enter">
        <div className="panel panel-wide">
          <h2>原始资料</h2>
          <div className="filter-grid">
            <input value={evidenceFilter.q} onChange={(e: any) => setEvidenceFilter((previous) => ({ ...previous, q: e.target.value }))} placeholder="keyword" />
            <select value={evidenceFilter.item_type} onChange={(e: any) => setEvidenceFilter((previous) => ({ ...previous, item_type: e.target.value }))}>
              <option value="">All evidence</option>
              <option value="job_post">Job post</option>
              <option value="interview_exp">Interview</option>
              <option value="user_note">Note</option>
            </select>
            <input value={evidenceFilter.source_type} onChange={(e: any) => setEvidenceFilter((previous) => ({ ...previous, source_type: e.target.value }))} placeholder="source type" />
            <input type="number" min="0" max="1" step="0.01" value={evidenceFilter.min_credibility} onChange={(e: any) => setEvidenceFilter((previous) => ({ ...previous, min_credibility: e.target.value }))} placeholder="min credibility" />
            <select value={evidenceFilter.sort} onChange={(e: any) => setEvidenceFilter((previous) => ({ ...previous, sort: e.target.value }))}>
              <option value="created_desc">Newest</option>
              <option value="created_asc">Oldest</option>
              <option value="credibility_desc">Credibility high</option>
              <option value="credibility_asc">Credibility low</option>
              <option value="title_asc">Title</option>
            </select>
            <button className="secondary-button" onClick={() => refresh().catch((err) => setError(String(err)))}>Apply</button>
          </div>
          {latestEvidence && <p className="muted">最新快照：{latestEvidence.snapshot_path}</p>}
          {evidence.map((item) => (
            <article key={item.id} className="item">
              <h3>{item.title}</h3>
              <p>type: {item.item_type} / base: {item.credibility_base} / effective: {item.credibility_effective}</p>
              <div className="inline-controls">
                <label>
                  单条权重
                  <input
                    type="number"
                    min="0"
                    max="1"
                    step="0.01"
                    placeholder="inherit"
                    value={credibilityDrafts[item.id] ?? ""}
                    onChange={(e: any) => setCredibilityDrafts((previous) => ({ ...previous, [item.id]: e.target.value }))}
                  />
                </label>
                <button className="secondary-button" onClick={() => saveEvidenceCredibility(item.id).catch((err) => setError(String(err)))}>
                  保存
                </button>
              </div>
              <p>{item.body_text.slice(0, 180)}</p>
              <div className="evidence-links">
                <a href={`${API_BASE}/evidence/${item.id}/raw`} target="_blank" rel="noreferrer">Raw</a>
                <a href={`${API_BASE}/evidence/${item.id}/snapshot`} target="_blank" rel="noreferrer">Snapshot</a>
                {item.source_url && <a href={item.source_url} target="_blank" rel="noreferrer">Source</a>}
              </div>
              <button className="secondary-button" onClick={() => createInterviewReport(item.id).catch((err) => setError(String(err)))}>
                生成面试情报
              </button>
              <button className="secondary-button danger-button" onClick={() => deleteEvidenceItem(item.id).catch((err) => setError(String(err)))}>
                删除证据
              </button>
            </article>
          ))}
        </div>
      </section>}

      {activeView === "prepare" && <section className="panel page-enter">
        <h2>面试/笔试情报</h2>
        {interviewReports.map((item) => (
          <article key={item.id} className="item">
            <h3>{[item.company, item.role].filter(Boolean).join(" · ") || "面经报告"}</h3>
            <p>confidence: {item.confidence_score}</p>
            <div className="tags">{item.stages.map((stage) => <span key={stage}>{stage}</span>)}</div>
            <div className="tags">{item.topics.map((topic) => <span key={topic}>{topic}</span>)}</div>
            {item.questions.length > 0 && (
              <ul>
                {item.questions.slice(0, 8).map((question) => <li key={question}>{question}</li>)}
              </ul>
            )}
          </article>
        ))}
      </section>}

      {activeView === "prepare" && <section className="panel page-enter">
        <h2>准备建议</h2>
        {(prepReport ? [prepReport] : preparationReports).map((item) => (
          <article key={item.id} className="item">
            <h3>Preparation · confidence {item.confidence_score}</h3>
            {Boolean(item.scope?.interview_scope) && <p className="muted">scope: {String(item.scope?.interview_scope)}</p>}
            <ReportBlock title="准备重点" items={item.focus_topics} />
            <ReportBlock title="Risk items" items={item.risk_items} />
            <ReportBlock title="行动建议" items={item.action_items} />
            {item.citations.length > 0 && (
              <div className="report-block">
                <h3>证据来源</h3>
                {item.citations.map((citation) => (
                  <p key={citation.evidence_item_id + citation.credibility}>
                    {citation.title} · credibility {citation.credibility}
                    {citation.source_url && <> / <a href={citation.source_url} target="_blank" rel="noreferrer">Source link</a></>}
                  </p>
                ))}
              </div>
            )}
          </article>
        ))}
      </section>}

      {activeView === "resume" && report && (
        <section className="panel page-enter">
          <h2>Gap 报告 · {report.total_score}/100</h2>
          <ReportBlock title="匹配证据" items={report.matched_evidence} />
          <ReportBlock title="Hard gaps" items={report.hard_gaps} />
          <ReportBlock title="Skill gaps" items={report.skill_gaps} />
          <ReportBlock title="证据缺口" items={report.evidence_gaps} />
          <ReportBlock title="面试风险" items={report.interview_risks} />
          <ReportBlock title="建议动作" items={report.recommendations} />
        </section>
      )}
    </AppShell>
  );
}

function ReportBlock({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="report-block">
      <h3>{title}</h3>
      {items.length ? <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul> : <p className="muted">暂无</p>}
    </div>
  );
}

function applicationStageRank(status: string) {
  const stages = ["draft", "ready", "applied", "written_test", "interview", "offer"];
  if (status === "rejected" || status === "withdrawn") return 2;
  const index = stages.indexOf(status);
  return index < 0 ? 0 : index;
}

function applicationStageName(status: string) {
  return ({
    draft: "准备材料", ready: "材料就绪", applied: "已投递",
    written_test: "笔试", interview: "面试", offer: "Offer",
  } as Record<string, string>)[status] || status;
}

function targetStatusLabel(status: string) {
  return ({ considering: "考虑中", preparing: "准备中", ready: "材料就绪", applied: "已投递", interviewing: "面试中", offer: "已获 Offer", rejected: "已结束", archived: "已归档" } as Record<string, string>)[status] || status;
}

function factTypeLabel(value: string) {
  return ({ skill: "技能", education: "教育", experience: "经历" } as Record<string, string>)[value] || value;
}

createRoot(document.getElementById("root")!).render(<App />);
