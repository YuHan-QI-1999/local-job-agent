# Implementation Status

This file tracks concrete MVP progress against `docs/PROJECT_DESIGN.md`.

## Current Slice

Implemented a runnable local-first skeleton:

- FastAPI backend.
- SQLite schema for sources, raw artifacts, snapshots, evidence items, chunks, job posts, job post versions, resumes, resume versions, resume facts, match reports, credibility profiles, model settings, RAG settings, RAG index status, search tasks, interview reports, preparation reports, and user memory items.
- Local artifact and snapshot file storage.
- Evidence import performs exact hash deduplication by content hash, item type, and source URL.
- Evidence raw text and snapshot text preview endpoints.
- Evidence delete API removes the evidence item, chunks, raw artifact, snapshot records, local raw/snapshot files, derived job/interview records, and job-linked application artifacts; resume-backed evidence is handled by the dedicated resume delete flow.
- Manual text evidence import.
- Basic evidence chunking.
- Deterministic JD parsing into `JobPost`.
- Job parsing deduplicates stable source URLs into one `JobPost`, updates `last_seen_at/status`, and records content changes in `job_post_versions`.
- Job versions API exposes version snapshots, source evidence IDs, content hashes, and observed times for traceability.
- Resume import keeps the original text visible, deduplicates repeated saves with the same name and content, and can immediately run a reviewable first-pass analysis.
- Resume analysis extracts skills, education clues, grouped company/internship/project experience blocks, and candidate job directions; it uses deterministic local rules by default and optional BYOK AI enhancement only when the matching privacy permission is enabled.
- The resume workbench presents a guided `导入 → 检查识别 → 确认方向` flow, keeps pending facts first, moves reviewed facts into a lower collapsible section, and supports rerunning analysis for an existing resume.
- Same-name resume options expose confirmed-fact counts and update times. Deleting one resume no longer removes a raw artifact shared by another resume; the shared artifact is cleaned only after its last resume is deleted.
- The direction page includes an explicit resume-to-direction onboarding path, returns visible success/empty/error feedback, scrolls generated results into view, and keeps all generated role/keyword suggestions opt-in and editable.
- Deterministic resume-to-job gap analysis.
- Match reports are persisted as low-trust local `match_report` evidence so RAG can retrieve gap, risk, and recommendation summaries with local citations.
- Resume facts API with `inferred`, `confirmed`, and `denied` statuses.
- Resume import seeds inferred skill facts from the parser.
- Resume fact upserts sync confirmed/inferred/denied facts into derived evidence chunks so RAG can retrieve user-confirmed facts and denied-fact guardrails with resume citations.
- Resume versions track initial imports and fact upserts with raw-text hashes, profile snapshots, fact snapshots, and summaries.
- Resume versions API exposes local version history for review and traceability.
- Resume version diff API compares profile fields and resume facts between two versions, grouping fact changes into added, removed, and changed items.
- Structured local memory API stores user preferences, constraints, facts, strategy notes, and notes as active or archived user-controlled records.
- Matching treats confirmed skills as usable evidence and denied skills as hard guardrails.
- Connector base interfaces and registry with `manual_text`.
- URL connector for public single-page imports.
- Article URL connector for user-provided public article links, including WeChat-style article URLs when normal HTML extraction works.
- Cautious job board URL connector example for user-provided job posting URLs only.
- Cautious job board search connector example for user-provided public listing/search URLs; it extracts same-origin likely job links with keyword filtering and max-result limits.
- Cautious interview/community source URL connector example for user-provided interview/written-test URLs only.
- Company career connector for limited same-origin public career page discovery.
- Text file connector for `.txt`, `.md`, `.markdown`, `.html`, and `.htm` imports.
- PDF file connector and image OCR connector are exposed in the connector registry.
- File upload accepts `.pdf` and common image formats; extraction uses optional local dependencies when installed.
- Structured JSON/CSV import accepts user-provided records, preserves per-record source URLs, creates local evidence/snapshots, and can parse job posts or interview reports.
- Connector API reports local optional dependency availability for PDF extraction and image OCR.
- Frontend connector list shows whether PDF/OCR dependencies are available and what is missing.
- Backend packaging defines optional extractor/export extras: `pdf`, `ocr`, `pdf-export`, and `all-extractors`.
- Chinese README documents backend/frontend setup, optional PDF/OCR/PDF-export dependencies, Tesseract requirement, dev dependencies, local data paths, task worker usage, batch job discovery workflows, and external embedding endpoints.
- `THIRD_PARTY.md` documents runtime dependencies and both batches of local reference projects; no third-party source code is currently copied into the project.
- Search task schema and local task service for batch URL imports.
- Batch URL task execution that imports each URL as evidence and parses job posts.
- Article URL batch task execution that imports user-provided public article links as `article` source evidence without auto-parsing them as jobs.
- Job board URL batch task execution that imports user-provided platform/job-board URLs as `job_board` evidence and parses job posts.
- Job board listing/search task execution that discovers likely job links from user-provided public listing pages, imports each discovered job as `job_board` evidence, and parses job posts.
- Interview source URL batch task execution that imports user-provided community/interview URLs as `forum_interview` evidence and structures interview reports.
- Company career discovery task with user-provided entry URLs, keyword filtering, max page limit, same-origin guardrail, and rate limiting.
- Task APIs create pending tasks and run imports in FastAPI background tasks so requests return immediately.
- Search tasks can be rerun explicitly; rerun resets only unfinished/failed items and preserves completed item evidence.
- Search tasks can be recovered in bulk when pending/running/failed/partial_failed tasks still have unfinished items, reusing the same unfinished-only rerun path.
- Local task worker CLI can run one recovery pass or loop periodically to recover unfinished batch imports after interrupted local runs.
- Credibility scoring defaults and default profile API.
- Credibility scoring includes a capped cross-source repetition boost when similar evidence appears across independent source types.
- User-editable default source-type credibility weights.
- Per-evidence credibility override with effective credibility shown in API, UI, and citations.
- Evidence list filtering/sorting by keyword, item type, source type, effective credibility, and created/title order.
- Job list filtering/sorting by keyword, company, city, skill, title, and first-seen order.
- Interview evidence parser and persisted interview reports.
- Interview report extraction for stages, topics, questions, role/company hints, and confidence score.
- Target-job workspace schema and APIs bind a selected job and resume without prematurely creating an application record.
- Target-job workspaces aggregate the latest match report, ranked interview evidence, question-level intelligence, preparation report, application status, and a deterministic next action.
- Job candidates have a persisted review state (`inbox`, `shortlisted`, or `ignored`); creating/opening a target job keeps its candidate state shortlisted.
- The default frontend is organized as a lazy-mode job-search duty desk: today actions, recommendations, target campaigns, and application progress.
- Search directions keep user-locked core roles/keywords separate from accepted role aliases and optional system-suggested exploration keywords.
- Resume- and local-market-based direction suggestions explain their source and remain opt-in; strict, balanced, and explore modes control query expansion.
- Daily search runs wrap internal search plans so ordinary users can start one search action while plan steps and connector details remain available under advanced details.
- The local action inbox surfaces required setup, queued and paused browser tasks, unfinished target practice, application reminders, automation failures, and unfinished target-campaign actions; the frontend refreshes this operational state while visible.
- Candidate dismissal reasons are stored locally for future recommendation-boundary improvement.
- Server-side job recommendations rank candidates against the active direction and return explainable core-role, alias, required-keyword, exclusion, city, salary, education, experience, freshness, duplicate, and prior-feedback signals.
- Feedback is associated with the active search direction; repeated company rejection and same-title direction rejection can lower later recommendations with a visible explanation.
- Search-term preview exposes the exact saved queries, expansion mode, active keywords, and exclusions before a daily run.
- Marking a candidate as interesting can automatically choose the best local resume, create the target campaign, run matching, attach existing interview evidence, generate initial preparation, and create bounded interview-search tasks.
- Target workspaces expose a readiness checklist and campaign brief containing qualitative fit, strengths, risks, focus topics, sample questions, and interview-source coverage without presenting the heuristic match score as scientific precision.
- Per-direction local automation policies schedule daily search plans while the backend process is running, with user-controlled time, timezone, public/platform source switches, last result, and next run persisted in SQLite.
- Local browser notifications are opt-in and surface only new browser actions that need human attention; no external notification service is involved.
- Browser extension authorization is a one-time local connection: verified tokens remain active until explicitly disconnected, older expiring tokens become persistent on their next successful verification, and the frontend shows connected/waiting/not-configured state without asking users to re-enter the token for each task.
- Target practice items turn interview questions, match risks, and preparation topics into editable local answer cards with todo, practicing, and ready states.
- Interview debriefs persist actual questions, strengths, gaps, outcome, difficulty, and next action as private local evidence; actual questions are automatically returned to the target practice queue.
- Interview evidence is linked by explainable tiers: exact company/role, close role, same company, same role, or general reference.
- Interview question extraction persists normalized question samples with stage, topic, type, and occurrence count while preserving raw wording and source evidence.
- Bounded Nowcoder query planning creates user-controlled local browser tasks for company/role interview-experience discovery.
- Interview intelligence includes an explainable coverage score, relevance-tier counts, process/question coverage, and explicit missing-information prompts.
- The interview collector guides users through query scope, source preparation, extension/login preflight, and human-readable browser resume actions.
- The browser extension supports visible, already-signed-in Nowcoder search/result/detail capture with the same login/CAPTCHA/risk-control pause boundary as job boards.
- Preparation reports that combine resume-job gap analysis with interview evidence.
- Evidence-grounded preparation focus topics, risk items, action items, and citations.
- Preparation report generation filters interview evidence by explicit company/role scope when available.
- Preparation report generation supports user-selected interview evidence scope: `strict`, `broad_role`, or `all`, and persists the chosen scope metadata.
- Application tracker schema and API for local application records, status updates, notes, source links, and persisted material packages.
- The application UI is organized as a per-job handoff sheet with carried-over job/resume context, a stage track, one primary next action, materials, and reminders; application stages synchronize back to the target-job workspace and duplicate records for the same job are avoided.
- Application material package generation that combines selected job, selected resume, confirmed facts, denied facts, match gaps, source URL, and a submission checklist.
- Application material packages include active local memory as context without converting memory into resume claims.
- Application packages treat denied resume facts as guardrails and expose required denied skills as `do_not_claim` instead of resume optimization input.
- Resume export schema and API for local Markdown, HTML, LaTeX, and PDF draft records tied to an application, resume, and job.
- Resume draft export writes Markdown, HTML, `.tex` LaTeX, or optional local PDF files into `data/exports` and stores the generated source content plus guardrails in SQLite.
- Resume draft export uses only user-confirmed facts as claimable material, lists inferred facts as excluded, and lists denied required skills as `do_not_claim`.
- LaTeX resume draft export escapes TeX special characters and does not require a local TeX compiler for MVP generation.
- PDF resume draft export uses the guarded HTML source and requires local WeasyPrint or `wkhtmltopdf`; it fails with a clear local dependency message otherwise.
- Resume optimization report schema and API tied to an application, resume, and job.
- Resume optimization splits suggestions into `direct_edits`, `needs_confirmation`, and `forbidden_claims` according to confirmed/inferred/denied fact status.
- Resume optimization reports persist no-fabrication guardrails and source URL metadata in SQLite.
- Resume optimization apply API turns user-selected `needs_confirmation` suggestions into confirmed resume facts and rejects direct/forbidden automatic application.
- Resume delete API removes resume facts, match/preparation reports, resume exports, optimization reports, resume evidence, raw/snapshot files, and export files, while preserving application records and detaching their resume/material package references.
- Application event/reminder schema and API for manual next steps, source-link opening tasks, deadlines, written tests, interviews, follow-ups, and notes.
- New application records seed safe manual next-step events: open the original source link and submit manually after reviewing the package.
- Application events support `todo`, `done`, and `skipped` statuses with optional due time and source URL, without automating form submission.
- Browser-assist API generates manual-only source-opening steps, local prefill notes, safety guardrails, and a local note event without submitting or filling external forms.
- JD and interview parsers include basic English company and role extraction for mixed-language evidence.
- BYOK AI service settings with provider presets for mainstream mainland China, global, local, and custom OpenAI-compatible services.
- API keys are excluded from SQLite and API responses; storage prefers the operating-system keyring with a user-only local-file fallback.
- A provider-neutral chat client supports OpenAI-compatible, Anthropic Messages, and Ollama request formats plus a privacy-safe connection test.
- Local-only providers force remote resume/evidence processing flags off at the service layer.
- Preparation reports use optional AI enhancement only when the required data permissions and credentials are present, and retain deterministic fallback output on model failure.
- Lexical local retrieval with citations.
- RAG can retrieve resume fact chunks, including denied-fact guardrails, through the resume evidence citation.
- RAG can retrieve match report evidence chunks for prior gap/risk/recommendation summaries.
- RAG answers return an insufficient-evidence response when no local chunk supports a query and downgrade low-credibility-only evidence to verification leads instead of confirmed conclusions.
- RAG adapter boundary with persisted retriever/vector-store settings, index status, and reindex API.
- SQLite vector RAG backend stores embeddings in `rag_embeddings`.
- Vector and hybrid retriever modes run locally with `vector_store=sqlite` and `embedding_provider=local_hash`.
- SQLite vector RAG can also use user-configured Ollama, LM Studio, or OpenAI-compatible embedding endpoints.
- Remote embedding endpoints are blocked for evidence chunks unless `allow_remote_evidence` is explicitly enabled in model privacy settings.
- Non-SQLite vector stores remain explicit adapter placeholders.
- React workspace organized around job-seeker intent, with primary navigation for job discovery, target-job dossiers, and application progress, plus secondary local data/settings tools.
- Each target-job dossier provides overview, resume match, interview intelligence, preparation, and progress tabs instead of mixing unrelated controls on one page.
- Workspace details include:
  - readable Chinese core workflow labels for import, task, matching, evidence, credibility, interview, and preparation panels.
  - importing job evidence,
  - parsing it as a job,
  - importing resume text,
  - confirming, inferring, or denying resume facts.
  - viewing selected resume version history.
  - viewing the latest resume version diff from the resume panel.
  - creating, listing, and archiving local memory items.
  - running gap analysis,
  - browsing jobs and evidence,
  - viewing job status and version history from the job list.
  - opening raw evidence text and local snapshot text through backend endpoints,
  - searching local evidence with citations,
  - filtering and sorting evidence and job lists.
  - viewing and editing RAG retriever/index settings.
  - selecting SQLite local hash vector retrieval and viewing indexed chunk counts.
  - viewing connectors and default source weights.
  - viewing connector dependency availability for local PDF/OCR extraction.
  - editing default source weights.
  - editing model provider, base URL, model names, and privacy flags.
  - editing per-evidence credibility overrides.
  - deleting non-resume evidence and its derived local records from the evidence list.
  - importing URL evidence.
  - importing local text/Markdown/HTML/PDF/image files.
  - importing structured JSON/CSV job or interview records.
  - creating batch URL import tasks.
  - selecting generic web page, article URL, job board URL, or interview source URL mode for batch URL imports.
  - discovering jobs from user-provided public job-board listing/search pages.
  - discovering jobs from user-provided company career pages.
  - viewing task status and item-level errors with short polling after task creation.
  - rerunning unfinished task items from the task detail view.
  - recovering unfinished batch tasks from the task panel after an interrupted local run.
  - selecting evidence type: job post, interview experience, or note.
  - generating and browsing interview/written-test intelligence reports.
  - generating preparation suggestions from selected resume and job with user-selectable interview evidence scope.
  - creating application records from the selected job/resume.
  - updating application status and notes.
  - generating source-linked application material packages with confirmed facts, denied-fact guardrails, skill gaps, and evidence gaps.
  - viewing active local memory included in application packages.
  - generating Markdown, HTML, LaTeX, and PDF resume draft exports from an application package.
  - previewing the generated resume draft and local export path.
  - generating resume optimization suggestions grouped by direct edits, needs-confirmation items, and forbidden claims.
  - explicitly confirming needs-confirmation optimization suggestions into local resume facts.
  - deleting the selected resume and its derived local reports/exports from the resume panel.
  - viewing and adding application events/reminders.
  - marking application events done or reopening them.
  - opening source links from application events.
  - generating browser-assist manual steps and local prefill notes for selected applications.

## Validation

Run from project root:

```powershell
backend\.venv\Scripts\python.exe -c "from pathlib import Path; [compile(p.read_text(encoding='utf-8'), str(p), 'exec') for p in Path('backend/app').rglob('*.py')]; compile(Path('backend/tests/test_mvp_flow.py').read_text(encoding='utf-8'), 'backend/tests/test_mvp_flow.py', 'exec'); print('syntax ok')"
```

Result: passed.

Run from project root:

```powershell
cd backend
.\.venv\Scripts\python.exe -c "from app.main import app; print(app.title)"
```

Result: printed `Local Job Intelligence Agent`.

Backend test suite:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

Result: passed with 80 tests, including grouped reviewable resume analysis, idempotent repeated resume saves, shared-artifact-safe resume deletion, explainable recommendation feedback/duplicate/freshness signals, saved search-term preview, user-controlled direction expansion, daily-run plan wrapping, automatic target-campaign preparation/readiness, candidate triage persistence, target-job workspaces, interview question intelligence and coverage, bounded Nowcoder tasks, target/plan generation, public discovery execution, HTML snapshots, browser pairing/task/capture lifecycle, platform pause states, URL guardrails, and worker leases.

Frontend build:

```powershell
cd frontend
npm.cmd run build
```

Result: passed.

Note: use `npm.cmd` in PowerShell if `npm.ps1` is blocked by the local execution policy.

Backend packaging config:

```powershell
backend\.venv\Scripts\python.exe -c "import tomllib; from pathlib import Path; data=tomllib.loads(Path('backend/pyproject.toml').read_text(encoding='utf-8')); extras=data['project']['optional-dependencies']; assert {'pdf','ocr','pdf-export','all-extractors','dev'} <= set(extras); print('pyproject ok')"
```

Result: passed.

Task worker CLI:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.tasks.worker --once
```

Result: printed `Recovered 0 unfinished task(s).`

## Manual Run

Backend:

```powershell
cd "E:\my project\job\backend"
.\.venv\Scripts\activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend:

```powershell
cd "E:\my project\job\frontend"
npm install
npm run dev
```

Open:

```text
http://127.0.0.1:5173
```

Optional task worker:

```powershell
cd "E:\my project\job\backend"
.\.venv\Scripts\activate
python -m app.tasks.worker --interval 10
```

## Implemented Job Search Agent Slice

Completed in the next-stage implementation:

1. Upgraded batch job discovery into a `Job Search Agent`:
   - user target and filter form,
   - company list management with company name, aliases, official site, career URL, target keywords, and enabled status,
   - company-career-first search plan for the current MVP,
   - public search or configurable search API connector for discovering official career pages and official job detail URLs,
   - limited-depth same-origin/same-site company career collection,
   - source URL, HTML/text snapshot, raw text, and content hash for every imported job, with screenshot capture as an optional browser-backed enhancement.
   - persisted search targets cover the complete filter set and persisted plans execute through ordinary resumable evidence-import tasks.
2. Added BOSS/Liepin/Zhaopin platform interfaces and the first local browser operator:
   - condition-form mode,
   - search-URL fallback mode,
   - current-page capture mode,
   - unpacked Manifest V3 extension using the user's already signed-in tab,
   - short-lived hashed pairing tokens and browser task claim/lease/heartbeat protocol,
   - HTML/text/visible screenshot capture into the existing Evidence Store and JobPost pipeline,
   - login/CAPTCHA/risk-control/layout-change pause and user resume,
   - no cookie export, CAPTCHA bypass, message sending, upload, application, or submission actions.
   - BOSS search-page option discovery and same-label application for city, experience, education, candidate/job type, and company size,
   - stable list-page execution with sequential background detail tabs, randomized pacing, and invalid/unrelated capture rejection.
3. Added collection guardrails:
   - no CAPTCHA bypass,
   - no paywall/login bypass,
   - low-frequency limited-page collection by default,
   - pause for user action on login, CAPTCHA, risk-control, or submission steps.
   - public evidence URLs reject non-HTTP schemes, literal private/loopback/link-local addresses, and responses larger than 5 MiB.
4. Kept application automation semi-automatic:
   - prepare material packages and prefill notes,
   - require user confirmation before applying, uploading, sending, or submitting.
5. Added small repository boundaries for search-agent persistence and task persistence/leases.
6. Production embedding providers behind the RAG adapter are available:
   - Ollama/OpenAI-compatible local endpoints,
   - optional Qdrant/Chroma clients after the SQLite local backend.
7. Expanded the local task worker with explicit leases and heartbeats so multiple workers cannot claim the same task concurrently.

## Following Slice

- Continue hardening selectors against real user-authorized platform pages and add adapter rule diagnostics/versioning as platform layouts change.
- Add recurring incremental search-plan refresh and stale/down inference for jobs no longer observed.
- Add configurable, explainable relevance scoring and shortlist ranking for discovered jobs.
