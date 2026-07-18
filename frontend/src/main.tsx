import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

const API_BASE = "http://127.0.0.1:8000/api";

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

type JobPost = {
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
  status: string;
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
  profile: { skills?: string[]; education?: string[]; summary?: string };
  facts: ResumeFact[];
  target_direction?: string | null;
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
  provider: "ollama" | "lmstudio" | "openai_compatible";
  base_url: string;
  model: string;
  embedding_model: string;
  local_only: boolean;
  allow_remote_resume: boolean;
  allow_remote_evidence: boolean;
  created_at: string;
  updated_at: string;
};

type SearchResult = {
  answer: string;
  retriever: string;
  low_confidence: boolean;
  citations: {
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

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { ...(isFormData ? {} : { "Content-Type": "application/json" }), ...(init?.headers ?? {}) },
    ...init,
  });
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

function App() {
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [jobs, setJobs] = useState<JobPost[]>([]);
  const [jobVersions, setJobVersions] = useState<Record<string, JobPostVersion[]>>({});
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [resumeVersions, setResumeVersions] = useState<ResumeVersion[]>([]);
  const [resumeVersionDiff, setResumeVersionDiff] = useState<ResumeVersionDiff | null>(null);
  const [selectedResume, setSelectedResume] = useState("");
  const [selectedJob, setSelectedJob] = useState("");
  const [report, setReport] = useState<MatchReport | null>(null);
  const [connectors, setConnectors] = useState<ConnectorInfo[]>([]);
  const [credibility, setCredibility] = useState<CredibilityProfile | null>(null);
  const [modelSettings, setModelSettings] = useState<ModelSettings | null>(null);
  const [modelSettingsDraft, setModelSettingsDraft] = useState<ModelSettings | null>(null);
  const [ragStatus, setRagStatus] = useState<RagStatus | null>(null);
  const [ragSettingsDraft, setRagSettingsDraft] = useState<RagStatus["settings"] | null>(null);
  const [memoryItems, setMemoryItems] = useState<MemoryItem[]>([]);
  const [sourceTypeWeights, setSourceTypeWeights] = useState<Record<string, number>>({});
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResult, setSearchResult] = useState<SearchResult | null>(null);
  const [evidenceFilter, setEvidenceFilter] = useState({ q: "", item_type: "", source_type: "", min_credibility: "", sort: "created_desc" });
  const [jobFilter, setJobFilter] = useState({ q: "", company: "", city: "", skill: "", sort: "first_seen_desc" });
  const [tasks, setTasks] = useState<SearchTask[]>([]);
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

  async function refresh() {
    const [e, j, r, c, cp, ms, rag, t, ir, pr, ar, mem] = await Promise.all([
      api<{ items: EvidenceItem[] }>(withParams("/evidence", evidenceFilter)),
      api<{ items: JobPost[] }>(withParams("/jobs", jobFilter)),
      api<{ items: Resume[] }>("/resumes"),
      api<{ items: ConnectorInfo[] }>("/connectors"),
      api<CredibilityProfile>("/credibility/default"),
      api<ModelSettings>("/settings/model"),
      api<RagStatus>("/rag/status"),
      api<{ items: SearchTask[] }>("/tasks"),
      api<{ items: InterviewReport[] }>("/interview"),
      api<{ items: PreparationReport[] }>("/preparation"),
      api<{ items: ApplicationRecord[] }>("/applications"),
      api<{ items: MemoryItem[] }>("/memory"),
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
    setModelSettings(ms);
    setModelSettingsDraft(ms);
    setRagStatus(rag);
    setRagSettingsDraft(rag.settings);
    setSourceTypeWeights(cp.weights.source_type ?? {});
    setTasks(t.items);
    setInterviewReports(ir.items);
    setPreparationReports(pr.items);
    setApplications(ar.items);
    setMemoryItems(mem.items);
    if (selectedApplication) {
      const refreshedApplication = ar.items.find((item) => item.id === selectedApplication.id);
      if (refreshedApplication) setSelectedApplication(refreshedApplication);
    }
    if (!selectedJob && j.items[0]) setSelectedJob(j.items[0].id);
    if (!selectedResume && r.items[0]) setSelectedResume(r.items[0].id);
  }

  useEffect(() => {
    refresh().catch((err) => setError(String(err)));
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
    setError("");
    const resume = await api<Resume>("/resumes", {
      method: "POST",
      body: JSON.stringify({ name: resumeName, text: resumeText }),
    });
    setSelectedResume(resume.id);
    setResumeText("");
    await refresh();
  }

  async function loadJobVersions(jobId: string) {
    setError("");
    const result = await api<{ items: JobPostVersion[] }>(`/jobs/${jobId}/versions`);
    setJobVersions((previous) => ({ ...previous, [jobId]: result.items }));
  }

  async function deleteSelectedResume() {
    if (!selectedResume) return;
    setError("");
    if (!window.confirm("Delete this resume and its derived reports/exports?")) {
      return;
    }
    await api<{ deleted: boolean }>(`/resumes/${selectedResume}`, { method: "DELETE" });
    setSelectedResume("");
    setReport(null);
    setPrepReport(null);
    setResumeExport(null);
    setResumeOptimization(null);
    setBrowserAssist(null);
    await refresh();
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
    setResumeExport(null);
    setResumeOptimization(null);
    setBrowserAssist(null);
    setApplicationStatus(result.status);
    setApplicationNotes(result.notes ?? "");
    await loadApplicationEvents(result.id);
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
      body: JSON.stringify({ query: searchQuery, limit: 5 }),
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
        local_only: modelSettingsDraft.local_only,
        allow_remote_resume: modelSettingsDraft.allow_remote_resume,
        allow_remote_evidence: modelSettingsDraft.allow_remote_evidence,
      }),
    });
    setModelSettings(updated);
    setModelSettingsDraft(updated);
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

  async function deleteEvidenceItem(evidenceId: string) {
    setError("");
    if (!window.confirm("Delete this evidence and derived records?")) {
      return;
    }
    await api<{ deleted: boolean }>(`/evidence/${evidenceId}`, { method: "DELETE" });
    await refresh();
  }

  return (
    <main>
      <header>
        <div>
          <h1>Local Job Intelligence Agent</h1>
          <p>本地优先的岗位证据、简历 gap 和求职情报工作台</p>
        </div>
      </header>

      {error && <div className="error">{error}</div>}

      <section className="grid">
        <div className="panel">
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
        </div>

        <div className="panel">
          <h2>Import Resume</h2>
          <label>
            简历名称
            <input value={resumeName} onChange={(e: any) => setResumeName(e.target.value)} />
          </label>
          <label>
            简历文本
            <textarea value={resumeText} onChange={(e: any) => setResumeText(e.target.value)} />
          </label>
          <button onClick={() => importResume().catch((err) => setError(String(err)))} disabled={!resumeText.trim()}>
            保存简历
          </button>
          <button className="secondary-button danger-button" onClick={() => deleteSelectedResume().catch((err) => setError(String(err)))} disabled={!selectedResume}>
            删除当前简历
          </button>
          <button className="secondary-button" onClick={() => loadResumeVersions().catch((err) => setError(String(err)))} disabled={!selectedResume}>
            Versions
          </button>
          <button className="secondary-button" onClick={() => loadResumeVersionDiff().catch((err) => setError(String(err)))} disabled={!selectedResume}>
            Diff latest versions
          </button>
          {resumeVersionDiff && (
            <div className="report-block">
              <h3>Resume version diff</h3>
              <p className="muted">
                {resumeVersionDiff.from_summary} / {resumeVersionDiff.to_summary}
              </p>
              <p className="muted">
                Added {resumeVersionDiff.fact_change_counts.added ?? 0} / Removed {resumeVersionDiff.fact_change_counts.removed ?? 0} / Changed{" "}
                {resumeVersionDiff.fact_change_counts.changed ?? 0}
              </p>
              {resumeVersionDiff.profile_changes.map((item) => (
                <p className="muted compact-item" key={item.field}>
                  profile {item.field}: {String(item.before ?? "")} -&gt; {String(item.after ?? "")}
                </p>
              ))}
              {resumeVersionDiff.fact_changes.map((item) => (
                <p className="muted compact-item" key={`${item.change_type}-${item.fact_type}-${item.value}`}>
                  {item.change_type} / {item.fact_type} / {item.value}
                  {item.change_type === "changed" &&
                    ` / ${String(item.before?.status ?? "")} -> ${String(item.after?.status ?? "")}`}
                </p>
              ))}
            </div>
          )}
          {resumeVersions.map((version) => (
            <p className="muted compact-item" key={version.id}>
              {version.created_at} 路 {version.version_type} 路 {version.summary} 路 facts {version.facts.length}
            </p>
          ))}
          <div className="divider" />
          <h3>Resume facts</h3>
          <div className="filter-grid">
            <select value={factType} onChange={(e: any) => setFactType(e.target.value)}>
              <option value="skill">Skill</option>
              <option value="experience">Experience</option>
              <option value="education">Education</option>
            </select>
            <input value={factValue} onChange={(e: any) => setFactValue(e.target.value)} placeholder="fact value" />
            <select value={factStatus} onChange={(e: any) => setFactStatus(e.target.value)}>
              <option value="confirmed">Confirmed</option>
              <option value="inferred">Inferred</option>
              <option value="denied">Denied</option>
            </select>
            <input value={factNote} onChange={(e: any) => setFactNote(e.target.value)} placeholder="note" />
            <button className="secondary-button" onClick={() => saveResumeFact().catch((err) => setError(String(err)))} disabled={!selectedResume || !factValue.trim()}>
              Save fact
            </button>
          </div>
          {resumes.find((resume) => resume.id === selectedResume)?.facts.map((fact) => (
            <p className="muted" key={fact.id}>
              {fact.status} 路 {fact.fact_type} 路 {fact.value}
            </p>
          ))}
        </div>
      </section>

      <section className="panel">
        <h2>Local Memory</h2>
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
      </section>

      <section className="panel">
        <h2>批量采集任务</h2>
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
              {task.name} 路 {task.status} 路 {task.imported_count}/{task.found_count}
            </button>
          ))}
        </div>
        {selectedTask && (
          <div className="task-detail">
            <h3>{selectedTask.name}</h3>
            <button className="secondary-button" onClick={() => rerunTask(selectedTask.id).catch((err) => setError(String(err)))} disabled={selectedTask.status === "running"}>
              Rerun unfinished
            </button>
            <p>{selectedTask.status} 路 imported {selectedTask.imported_count} 路 parsed jobs {selectedTask.parsed_job_count}</p>
            {selectedTask.errors.length > 0 && <pre>{selectedTask.errors.join("\n")}</pre>}
            {selectedTask.items?.map((item) => (
              <article className="item" key={item.id}>
                <p>{item.status} 路 {item.source_url}</p>
                {item.job_post_id && <p className="muted">job: {item.job_post_id}</p>}
                {item.error && <p className="error-text">{item.error}</p>}
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="panel">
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
      </section>

      <section className="grid">
        <div className="panel">
          <h2>Application Tracker</h2>
          <div className="row application-row">
            <label>
              Status
              <select value={applicationStatus} onChange={(e: any) => setApplicationStatus(e.target.value)}>
                <option value="draft">Draft</option>
                <option value="ready">Ready</option>
                <option value="applied">Applied</option>
                <option value="written_test">Written test</option>
                <option value="interview">Interview</option>
                <option value="offer">Offer</option>
                <option value="rejected">Rejected</option>
                <option value="withdrawn">Withdrawn</option>
              </select>
            </label>
            <label className="wide-field">
              Notes
              <textarea value={applicationNotes} onChange={(e: any) => setApplicationNotes(e.target.value)} placeholder="deadline, channel, contact, reminders" />
            </label>
            <button onClick={() => createApplicationRecord().catch((err) => setError(String(err)))} disabled={!selectedJob}>
              Create application
            </button>
          </div>
          <div className="task-list">
            {applications.map((item) => {
              const job = jobs.find((candidate) => candidate.id === item.job_post_id);
              return (
                <button className="secondary-button" key={item.id} onClick={() => loadApplicationRecord(item.id).catch((err) => setError(String(err)))}>
                  {(job?.title ?? item.job_post_id).slice(0, 42)} 路 {item.status}
                </button>
              );
            })}
          </div>
        </div>

        <div className="panel">
          <h2>Application Package</h2>
          {selectedApplication ? (
            <div>
              <p className="muted">
                {selectedApplication.status} 路 job {selectedApplication.job_post_id}
              </p>
              <div className="button-row">
                <button className="secondary-button" onClick={() => updateApplicationRecord().catch((err) => setError(String(err)))}>
                  Save status/notes
                </button>
                <button onClick={() => generateApplicationMaterials().catch((err) => setError(String(err)))}>
                  Generate package
                </button>
                <button className="secondary-button" onClick={() => generateBrowserAssist().catch((err) => setError(String(err)))}>
                  Browser assist
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("markdown").catch((err) => setError(String(err)))}>
                  Generate Markdown draft
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("html").catch((err) => setError(String(err)))}>
                  Generate HTML draft
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("latex").catch((err) => setError(String(err)))}>
                  Generate LaTeX draft
                </button>
                <button className="secondary-button" onClick={() => generateResumeExport("pdf").catch((err) => setError(String(err)))}>
                  Generate PDF draft
                </button>
                <button className="secondary-button" onClick={() => generateResumeOptimization().catch((err) => setError(String(err)))}>
                  Generate optimization
                </button>
                {selectedApplication.source_url && (
                  <a className="link-button" href={selectedApplication.source_url} target="_blank" rel="noreferrer">
                    Open source
                  </a>
                )}
              </div>
              <div className="report-block">
                <h3>Application Events</h3>
                <div className="filter-grid">
                  <select value={eventType} onChange={(e: any) => setEventType(e.target.value)}>
                    <option value="deadline">Deadline</option>
                    <option value="open_source">Open source</option>
                    <option value="submit">Submit</option>
                    <option value="written_test">Written test</option>
                    <option value="interview">Interview</option>
                    <option value="follow_up">Follow up</option>
                    <option value="note">Note</option>
                    <option value="todo">Todo</option>
                  </select>
                  <input value={eventTitle} onChange={(e: any) => setEventTitle(e.target.value)} placeholder="next step title" />
                  <input value={eventDueAt} onChange={(e: any) => setEventDueAt(e.target.value)} placeholder="due at, e.g. 2026-08-01T20:00:00Z" />
                  <input value={eventNote} onChange={(e: any) => setEventNote(e.target.value)} placeholder="note" />
                  <button className="secondary-button" onClick={() => createApplicationEvent().catch((err) => setError(String(err)))} disabled={!eventTitle.trim()}>
                    Add event
                  </button>
                </div>
                {applicationEvents.map((item) => (
                  <article className="item compact-item" key={item.id}>
                    <h3>{item.title}</h3>
                    <p className="muted">
                      {item.event_type} 路 {item.status}{item.due_at ? ` 路 due ${item.due_at}` : ""}
                    </p>
                    {item.note && <p>{item.note}</p>}
                    <div className="button-row">
                      {item.status !== "done" && (
                        <button className="secondary-button" onClick={() => updateApplicationEventStatus(item.id, "done").catch((err) => setError(String(err)))}>
                          Mark done
                        </button>
                      )}
                      {item.status === "done" && (
                        <button className="secondary-button" onClick={() => updateApplicationEventStatus(item.id, "todo").catch((err) => setError(String(err)))}>
                          Reopen
                        </button>
                      )}
                      {item.source_url && (
                        <a className="link-button" href={item.source_url} target="_blank" rel="noreferrer">
                          Open source
                        </a>
                      )}
                    </div>
                  </article>
                ))}
              </div>
              {browserAssist && (
                <div className="report-block">
                  <h3>Browser Assist</h3>
                  <p className="muted">Manual-only. No automatic submission or form filling.</p>
                  {browserAssist.source_url && (
                    <a className="link-button" href={browserAssist.source_url} target="_blank" rel="noreferrer">
                      Open source
                    </a>
                  )}
                  <ReportBlock title="Manual steps" items={browserAssist.manual_steps} />
                  <ReportBlock title="Safety guardrails" items={browserAssist.safety_guardrails} />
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
                  <p className="muted">{resumeExport.format} 路 {resumeExport.content_path}</p>
                  <pre>{resumeExport.content_text}</pre>
                </div>
              )}
              {resumeOptimization && (
                <div className="report-block">
                  <h3>Resume Optimization</h3>
                  <p className="muted">No-fabrication guardrail: direct edits require confirmed facts.</p>
                  <ReportBlock
                    title="Direct edits"
                    items={resumeOptimization.direct_edits.map((item) => `${item.section} 路 ${item.action} 路 ${item.text} 路 ${item.reason}`)}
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
                    items={resumeOptimization.forbidden_claims.map((item) => `${item.section} 路 ${item.action} 路 ${item.text} 路 ${item.reason}`)}
                  />
                </div>
              )}
            </div>
          ) : (
            <p className="muted">Create or select an application to generate a local, source-linked package.</p>
          )}
        </div>
      </section>

      <section className="grid">
        <div className="panel">
          <h2>Evidence Search</h2>
          <label>
            问题或关键词
            <input value={searchQuery} onChange={(e: any) => setSearchQuery(e.target.value)} placeholder="Redis MySQL 面试风险" />
          </label>
          <button onClick={() => searchEvidence().catch((err) => setError(String(err)))} disabled={!searchQuery.trim()}>
            检索本地证据
          </button>
          {searchResult && (
            <div className="search-result">
              <pre>{searchResult.answer}</pre>
              {searchResult.citations.map((citation) => (
                <article key={citation.evidence_item_id + citation.score} className="item">
                  <h3>{citation.title}</h3>
                  <p>score: {citation.score} 路 credibility: {citation.credibility}</p>
                  {citation.source_url && <a href={citation.source_url} target="_blank" rel="noreferrer">Source link</a>}
                  {citation.snapshot_path && <p className="muted">snapshot: {citation.snapshot_path}</p>}
                </article>
              ))}
            </div>
          )}
        </div>

        <div className="panel">
          <h2>Connectors and Credibility</h2>
          <h3>Connectors</h3>
          <div className="tags">
            {connectors.map((connector) => (
              <span key={connector.name} title={connector.details ?? connector.requirements.join(", ")}>
                {connector.name} 路 {connector.risk_level} 路 {connector.available ? "available" : "missing deps"}
              </span>
            ))}
          </div>
          {connectors.filter((connector) => !connector.available).map((connector) => (
            <p className="muted" key={`${connector.name}-details`}>
              {connector.name}: {connector.details}
            </p>
          ))}
          <h3>默认来源权重</h3>
          {credibility && Object.entries(sourceTypeWeights).map(([key, value]) => (
            <label key={key}>
              {key}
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
          {modelSettingsDraft && (
            <div className="settings-block">
              <h3>Model & Privacy</h3>
              <label>
                Provider
                <select
                  value={modelSettingsDraft.provider}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, provider: e.target.value })}
                >
                  <option value="ollama">Ollama</option>
                  <option value="lmstudio">LM Studio</option>
                  <option value="openai_compatible">OpenAI Compatible</option>
                </select>
              </label>
              <label>
                Base URL
                <input
                  value={modelSettingsDraft.base_url}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, base_url: e.target.value })}
                />
              </label>
              <label>
                Chat model
                <input
                  value={modelSettingsDraft.model}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, model: e.target.value })}
                />
              </label>
              <label>
                Embedding model
                <input
                  value={modelSettingsDraft.embedding_model}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, embedding_model: e.target.value })}
                />
              </label>
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={modelSettingsDraft.local_only}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && {
                    ...previous,
                    local_only: e.target.checked,
                    allow_remote_resume: e.target.checked ? false : previous.allow_remote_resume,
                    allow_remote_evidence: e.target.checked ? false : previous.allow_remote_evidence,
                  })}
                />
                Local only
              </label>
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={modelSettingsDraft.allow_remote_resume}
                  disabled={modelSettingsDraft.local_only}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, allow_remote_resume: e.target.checked })}
                />
                Allow remote resume processing
              </label>
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={modelSettingsDraft.allow_remote_evidence}
                  disabled={modelSettingsDraft.local_only}
                  onChange={(e: any) => setModelSettingsDraft((previous) => previous && { ...previous, allow_remote_evidence: e.target.checked })}
                />
                Allow remote evidence processing
              </label>
              <button onClick={() => saveModelSettings().catch((err) => setError(String(err)))}>
                Save model settings
              </button>
              {modelSettings && <p className="muted">Saved: {modelSettings.provider} 路 {modelSettings.model}</p>}
            </div>
          )}
          {ragSettingsDraft && (
            <div className="settings-block">
              <h3>RAG Index</h3>
              <label>
                Retriever
                <select
                  value={ragSettingsDraft.retriever}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && {
                    ...previous,
                    retriever: e.target.value,
                    vector_store: e.target.value === "lexical" ? "none" : (previous.vector_store === "none" ? "sqlite" : previous.vector_store),
                    embedding_provider: e.target.value === "lexical" ? "none" : (previous.embedding_provider === "none" ? "local_hash" : previous.embedding_provider),
                  })}
                >
                  <option value="lexical">Lexical</option>
                  <option value="hybrid">Hybrid</option>
                  <option value="vector">Vector</option>
                </select>
              </label>
              <label>
                Vector store
                <select
                  value={ragSettingsDraft.vector_store}
                  disabled={ragSettingsDraft.retriever === "lexical"}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, vector_store: e.target.value })}
                >
                  <option value="none">None</option>
                  <option value="sqlite">SQLite local</option>
                  <option value="qdrant">Qdrant</option>
                  <option value="chroma">Chroma</option>
                </select>
              </label>
              <label>
                Embedding provider
                <select
                  value={ragSettingsDraft.embedding_provider}
                  disabled={ragSettingsDraft.retriever === "lexical"}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, embedding_provider: e.target.value })}
                >
                  <option value="none">None</option>
                  <option value="local_hash">Local hash</option>
                  <option value="ollama">Ollama</option>
                  <option value="lmstudio">LM Studio</option>
                  <option value="openai_compatible">OpenAI Compatible</option>
                </select>
              </label>
              <label>
                Embedding model
                <input
                  value={ragSettingsDraft.embedding_model ?? ""}
                  disabled={ragSettingsDraft.retriever === "lexical"}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, embedding_model: e.target.value })}
                />
              </label>
              <label>
                Top K
                <input
                  type="number"
                  min="1"
                  max="50"
                  value={ragSettingsDraft.top_k}
                  onChange={(e: any) => setRagSettingsDraft((previous) => previous && { ...previous, top_k: Number(e.target.value) })}
                />
              </label>
              <label>
                Min score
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
                  Save RAG settings
                </button>
                <button className="secondary-button" onClick={() => rebuildRagIndex().catch((err) => setError(String(err)))}>
                  Rebuild index
                </button>
              </div>
              {ragStatus && (
                <p className="muted">
                  Index: {ragStatus.index.status} 路 chunks {ragStatus.index.chunk_count} 路 retriever {ragStatus.index.retriever}
                  {"indexed_chunk_count" in ragStatus.index.metadata && <> 路 indexed {String(ragStatus.index.metadata.indexed_chunk_count)}</>}
                </p>
              )}
            </div>
          )}
        </div>
      </section>

      <section className="grid">
        <div className="panel">
          <h2>Jobs</h2>
          <div className="filter-grid">
            <input value={jobFilter.q} onChange={(e: any) => setJobFilter((previous) => ({ ...previous, q: e.target.value }))} placeholder="keyword" />
            <input value={jobFilter.company} onChange={(e: any) => setJobFilter((previous) => ({ ...previous, company: e.target.value }))} placeholder="company" />
            <input value={jobFilter.city} onChange={(e: any) => setJobFilter((previous) => ({ ...previous, city: e.target.value }))} placeholder="city" />
            <input value={jobFilter.skill} onChange={(e: any) => setJobFilter((previous) => ({ ...previous, skill: e.target.value }))} placeholder="skill" />
            <select value={jobFilter.sort} onChange={(e: any) => setJobFilter((previous) => ({ ...previous, sort: e.target.value }))}>
              <option value="first_seen_desc">Newest</option>
              <option value="first_seen_asc">Oldest</option>
              <option value="title_asc">Title</option>
              <option value="company_asc">Company</option>
            </select>
            <button className="secondary-button" onClick={() => refresh().catch((err) => setError(String(err)))}>Apply</button>
          </div>
          {jobs.map((job) => (
            <article key={job.id} className="item">
              <h3>{job.title}</h3>
              <p>{[job.company_name_raw, job.city, job.salary_text, job.education, job.experience].filter(Boolean).join(" 路 ")}</p>
              <p className="muted">status: {job.status}</p>
              <div className="tags">{job.skills.map((skill) => <span key={skill}>{skill}</span>)}</div>
              <div className="button-row">
                <button className="secondary-button" onClick={() => loadJobVersions(job.id).catch((err) => setError(String(err)))}>
                  Versions
                </button>
              </div>
              {jobVersions[job.id]?.map((version) => (
                <p className="muted compact-item" key={version.id}>
                  {version.observed_at} 路 {version.title} 路 {version.snapshot.skills?.join(", ") || "no skills"} 路 evidence {version.evidence_item_id}
                </p>
              ))}
              {job.source_url && <a href={job.source_url} target="_blank" rel="noreferrer">Source link</a>}
            </article>
          ))}
        </div>

        <div className="panel">
          <h2>Evidence</h2>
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
      </section>

      <section className="panel">
        <h2>面试/笔试情报</h2>
        {interviewReports.map((item) => (
          <article key={item.id} className="item">
            <h3>{[item.company, item.role].filter(Boolean).join(" 路 ") || "面经报告"}</h3>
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
      </section>

      <section className="panel">
        <h2>准备建议</h2>
        {(prepReport ? [prepReport] : preparationReports).map((item) => (
          <article key={item.id} className="item">
            <h3>Preparation 路 confidence {item.confidence_score}</h3>
            {item.scope?.interview_scope && <p className="muted">scope: {String(item.scope.interview_scope)}</p>}
            <ReportBlock title="准备重点" items={item.focus_topics} />
            <ReportBlock title="Risk items" items={item.risk_items} />
            <ReportBlock title="行动建议" items={item.action_items} />
            {item.citations.length > 0 && (
              <div className="report-block">
                <h3>证据来源</h3>
                {item.citations.map((citation) => (
                  <p key={citation.evidence_item_id + citation.credibility}>
                    {citation.title} 路 credibility {citation.credibility}
                    {citation.source_url && <> / <a href={citation.source_url} target="_blank" rel="noreferrer">Source link</a></>}
                  </p>
                ))}
              </div>
            )}
          </article>
        ))}
      </section>

      {report && (
        <section className="panel">
          <h2>Gap Report 路 {report.total_score}/100</h2>
          <ReportBlock title="匹配证据" items={report.matched_evidence} />
          <ReportBlock title="Hard gaps" items={report.hard_gaps} />
          <ReportBlock title="Skill gaps" items={report.skill_gaps} />
          <ReportBlock title="证据缺口" items={report.evidence_gaps} />
          <ReportBlock title="面试风险" items={report.interview_risks} />
          <ReportBlock title="寤鸿鍔ㄤ綔" items={report.recommendations} />
        </section>
      )}
    </main>
  );
}

function ReportBlock({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="report-block">
      <h3>{title}</h3>
      {items.length ? <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul> : <p className="muted">鏆傛棤</p>}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
