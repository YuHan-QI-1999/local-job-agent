# AI 求职情报 Agent 架构调研

本文基于 `reference/batch-1` 中的第一批参考项目整理，目标是为一个开源、本地优先、支持批量岗位采集、简历 gap analysis、面经/笔试证据聚合、RAG 引用和用户可控可信度的求职情报系统确定设计边界。

## 目标定位

本项目不内置或分发第三方面经数据库、岗位数据库、题库数据库。项目提供的是本地运行的软件能力：

- 连接和采集公开/用户授权来源。
- 保存原始链接、快照、文件和内容 hash。
- 将岗位、面经、简历、截图、PDF 等材料结构化。
- 构建本地证据库和 RAG 索引。
- 基于证据输出简历与岗位 gap、面试/笔试情报、准备建议。
- 允许用户自行配置来源、可信度权重、本地/远程模型和数据保留策略。

核心产品定义：

> 一个可追溯、可更新、可解释、用户可控的本地求职情报库，而不是替用户编造答案或批量搬运第三方数据的平台。

## 参考项目矩阵

| 项目 | 主要能力 | 可借鉴点 | 不建议照搬点 |
| --- | --- | --- | --- |
| FaceTomato | 简历解析、JD 匹配、简历优化、面经题库检索、RAG、模拟面试 | FastAPI + React 的求职工作流拆分；面经 SQLite 检索；JD match schema；runtime model config；RAG 可选依赖 | Release 附件提供面经数据库的模式不适合本项目；模拟面试不是首要主线；AGPL 代码不能直接复制到宽松许可证项目 |
| mcp-jobs | MCP 岗位搜索与岗位详情工具 | 把岗位搜索封装成工具接口；搜索和详情两个核心 tool；零配置启动体验 | 仅 MCP 不够做完整本地工作台；需要补足持久化、快照、证据链、RAG 和用户设置 |
| job-search-agent | Playwright 多平台采集、简历解析、岗位匹配、Web 管理 | 平台登录态保存；采集任务模型；招聘平台 scraper 层；jobs/matches/tasks/resumes 数据表 | 证据治理不足；岗位原始快照和来源可信度不够中心化；面经证据/RAG 不是核心 |
| JobSpy | 多站点岗位抓取库和统一 JobPost schema | `Scraper` 抽象、统一岗位模型、参数化搜索、并发多源聚合 | 海外平台为主；README 提到 proxy 绕 blocking，本项目不应默认鼓励规避平台风控 |
| ai-job-scraper | 本地优先岗位搜索、公司官网 career page 抽取、SQLite FTS、内容 hash 同步 | 公司列表 + career URL 管理；公司官网优先；JobSpy + AI extraction 两层采集；content hash 同步；max jobs per company 限制 | 强依赖海外 AI/ML 公司场景和 Streamlit；README 提到住宅代理，不适合作为本项目默认路线；GPU/vLLM 配置过重 |
| Resume-Matcher | 简历针对 JD 定制、评分、关键词、模板、PDF 导出 | Master resume 思路；结构化简历到多模板导出；本地/远程模型兼容；cover letter 和 application tracker 可参考 | “tailored resume” 容易滑向过度包装，需要强 guardrail；不应让 LLM 自由编造经历 |
| kotaemon | 文档 RAG UI、多模型、本地模型、引用和 PDF 预览 | Citation UI、混合检索、低相关性 warning、用户可配置模型和 prompt、多文档 QA | Gradio app 形态不适合作为本项目主 UI；过重的通用 RAG 框架可借鉴思想，不必整体引入 |
| localrag | 本地 RAG CLI，Ollama + Qdrant + MarkItDown | local-first 模型链路；文件夹索引；多格式文档解析；简单 source table 输出 | CLI 不够支撑复杂求职工作台；缺少领域数据模型和证据可信度 |
| JD Lens | 截图 OCR 导入 JD、简历脱敏、市场需求分析 | 截图/OCR 是平台强风控时的低风险入口；简历脱敏；规则 + LLM 混合解析 | macOS Vision OCR 不跨平台；只覆盖少数岗位方向；本地 JSON 适合轻量原型但不适合复杂证据关系 |

## 关键设计结论

### 0. 批量搜索必须做成 Job Search Agent，但 MVP 优先公司官网

仅支持“用户粘贴招聘平台搜索 URL”不够。那只是把采集动作自动化，但搜索、筛选、换关键词、跨平台查找这些重复劳动仍然留给了用户。

现阶段 MVP 先把公司官网招聘页做通，而不是先做 BOSS。理由：

- 公司官网是更高可信来源，通常比第三方平台更适合作为 evidence-first 的基础数据。
- 公司官网岗位详情页更容易保留稳定原网址、HTML 快照和版本变化。
- 合规风险和账号风控压力低于登录态招聘平台。
- 可以先验证公司列表、career 入口发现、岗位详情页抽取、去重、版本管理、原链接跳转这条核心闭环。

本项目岗位搜索的长期设计仍然是：

```text
用户求职目标
  -> 搜索条件表单
  -> 搜索计划生成
  -> 多平台 connector 执行
  -> 本地授权浏览器采集
  -> 岗位证据保存
  -> 去重、初筛、优先级排序
  -> 匹配分析和面试情报聚合
```

公司官网 MVP 至少需要支持四种入口：

- 目标公司列表：用户维护公司名、别名、官网、career URL、关注岗位关键词和启用状态。
- 官网发现模式：系统通过公开搜索或站内链接发现 `careers`、`jobs`、`join-us`、`campus`、`social-recruitment` 等招聘入口。
- Career URL 模式：用户直接提供公司招聘入口 URL。
- 岗位详情 URL 模式：用户直接提供岗位详情 URL。

公司官网采集必须做到：

- 每个岗位保留原始 `source_url`。
- 保存 HTML/文本快照、content_hash、collected_at。
- 只做有限深度、同源或同站抓取。
- 对同一 URL 或同一公司同标题岗位做去重和版本更新。
- 对缺少详情页 URL 的岗位降低可信度或标记为列表页摘要。

招聘平台 connector 后续至少需要支持三种入口：

- 条件表单模式：用户在软件里填写关键词、城市、薪资、经验、学历、行业、公司规模、融资阶段等条件，系统生成平台搜索参数或浏览器操作步骤。
- 搜索 URL 模式：用户已经在平台筛好条件，直接粘贴 URL，作为平台参数变化或特殊筛选条件的兜底。
- 当前页采集模式：用户已经在浏览器打开搜索页或岗位详情页，系统采集当前页，适合登录态、验证码、风控较强的平台。

BOSS 直聘仍然是后续重点 connector，而不是普通 URL connector；但它应在公司官网 MVP 闭环稳定后实现。后续目标是：软件内置 BOSS 条件表单，使用用户本地授权浏览器执行搜索、翻页、打开详情页、保存链接/快照/截图/正文，再解析为统一 `JobPost`。同时保留搜索 URL 兜底入口。

合规边界不变：不绕验证码、不绕登录限制、不绕付费墙、不默认高频整站抓取、不做全自动批量投递。

参考项目实现方式：

- `mcp-jobs`：提供 `mcp_search_job` 和 `mcp_job_detail` 两个 MCP tool；搜索参数是 `keyword/city/salary/workYear/page`；底层通过 `jobSearchUrls` 遍历站点，用 `urlBuilder` 生成搜索 URL，再用 Playwright + CSS selector rules 提取列表和详情。可借鉴 tool 边界、参数化搜索、站点规则配置，但需要补 Evidence Store、快照、原链接版本链。
- `ai-job-scraper`：以公司列表和 career URL 为核心，README 描述为 `JobSpy` 处理结构化 job boards，`ScrapeGraphAI` 处理公司 career pages；数据层使用 SQLite、FTS5、content hash 同步和 max jobs per company 限制。可借鉴公司官网优先、content hash 同步、后台任务进度和本地搜索，但不采用其住宅代理默认思路。
- `JobSpy`：提供 `scrape_jobs(site_name, search_term, location, results_wanted, ...)` 的统一聚合接口和标准输出 schema。可作为海外/通用 job board 适配参考，不作为国内 MVP 主路径。

### 1. 产品形态

推荐采用：

```text
Local Web App + 可选 MCP Server + 后续可选浏览器扩展
```

理由：

- Local Web App 最适合开源本地项目，用户启动后通过浏览器使用。
- Python 负责采集、OCR、RAG、LLM pipeline、数据处理。
- TypeScript/React 负责复杂工作台 UI。
- MCP Server 可以把本地求职情报库暴露给 Codex、Claude Desktop、Cursor、Cherry Studio 等客户端。
- 浏览器扩展适合后续做“当前页面保存到本地证据库”，不是 MVP 必需。

推荐技术栈：

```text
Backend: Python 3.11/3.12 + FastAPI + SQLAlchemy + Pydantic
Frontend: Vite React + TypeScript
Crawler: Python Playwright + httpx/readability/trafilatura
Database: SQLite first, PostgreSQL compatible later
Vector Store: LanceDB first, Qdrant optional
Queue: local task runner first, Celery/RQ later
OCR: PaddleOCR first, Tesseract fallback, platform OCR optional
LLM: OpenAI-compatible API + Ollama + LM Studio
Embedding: OpenAI-compatible + local bge-m3/jina/m3e/Ollama embeddings
Document parsing: MarkItDown / pypdf / python-docx / unstructured optional
Resume export: HTML/CSS to PDF first, LaTeX optional advanced path
```

### 2. MVP 应该是“厚 MVP”

如果 MVP 只做“粘贴 JD + 简历分析”，无法验证这个项目最重要的采集、证据、RAG、可信度和本地工作台能力。建议 MVP 直接做一条完整闭环：

```text
批量搜索岗位
  -> 保存原始证据和快照
  -> 结构化岗位
  -> 导入/解析简历
  -> 简历-JD gap analysis
  -> 导入面经/笔试证据
  -> RAG 聚合高频信息
  -> 带 citation 的准备建议
  -> 用户调权重和修正结论
```

MVP 最小可测功能：

- Source Connector 框架。
- URL 单页导入、批量搜索任务、文本/PDF/Markdown 导入、截图 OCR 导入。
- 至少一个公司官网招聘页 connector，一个公开搜索/官网发现 connector，一个面经/社区文本导入 connector。
- 招聘平台 connector 在 MVP 中保留接口设计，但不作为第一优先实现。
- Raw Artifact、Snapshot、Evidence Item 三层证据模型。
- JD 结构化解析和版本管理。
- 简历解析、用户确认、结构化 resume profile。
- Job-Resume gap analysis。
- Evidence-first RAG：答案必须带来源。
- 用户可调 credibility 权重。
- 本地模型和 OpenAI-compatible 模型配置。
- 基础工作台 UI：岗位、证据、简历、匹配报告、设置。

## 模块边界

### Source Connector Layer

职责：

- 采集或导入来源材料。
- 生成原始证据 `RawArtifact`。
- 生成页面/文件快照 `SourceSnapshot`。
- 抽取正文和基础 metadata。
- 输出统一的 `EvidenceItem` 或 `StructuredJob`。

Connector 类型：

```text
web_page_connector
company_career_connector
job_board_connector
platform_browser_connector
search_engine_connector
wechat_article_connector
nowcoder/interview_connector
pdf_connector
image_ocr_connector
html_snapshot_connector
manual_text_connector
markdown_connector
browser_extension_connector (later)
```

平台招聘 connector 需要额外分层：

```text
Search Form Adapter:
  把本项目的通用筛选条件映射为平台参数或操作步骤。

Browser Operator:
  使用用户本地浏览器会话执行搜索、翻页、详情页打开、截图和 HTML 保存。

List Extractor:
  从搜索结果页提取岗位卡片、详情链接、公司、城市、薪资、经验、学历等摘要字段。

Detail Extractor:
  从详情页提取 JD 原文和结构化字段，并保存 source_url/snapshot/content_hash。

Checkpoint:
  遇到登录、验证码、风控、页面结构变化时暂停，等待用户确认或切换到 URL/当前页采集模式。
```

Connector 必须遵守：

- 不绕验证码。
- 不绕付费墙。
- 不默认批量整站抓取。
- 不默认上传用户数据。
- 每条输出必须带 `source_url` 或本地快照/上传文件引用。
- 保存 `content_hash`，支持去重和版本变化检测。

### Evidence Store

职责：

- 保存所有原始材料。
- 管理来源、快照、hash、导入时间、许可/合规提示。
- 支撑 RAG citation 和 UI 原文查看。

核心对象：

```text
Source
RawArtifact
SourceSnapshot
EvidenceItem
EvidenceChunk
Citation
```

原则：

- AI 结论不能只引用 chunk，必须能回到 artifact/snapshot/source。
- 原文、结构化字段、RAG chunk 分开保存。
- 用户可以删除、禁用、重新索引某个来源。

### Job Intelligence

职责：

- 将岗位原文结构化。
- 做岗位去重、版本管理、公司/岗位实体归一。
- 维护岗位搜索任务和岗位状态。
- 根据用户求职目标对搜索结果做初筛和优先级排序。
- 将不同平台、公司官网和社区招聘信息中的同一岗位归一到同一实体或候选重复组。

主要能力：

```text
job search task
search plan
job detail fetch
job parser
job version diff
job dedup/entity resolution
job taxonomy tagging
application status tracking
```

### Resume Intelligence

职责：

- 解析简历。
- 生成可编辑 profile。
- 管理简历版本。
- 根据岗位生成 gap analysis 和简历表达建议。

需要严格区分：

```text
confirmed_fact: 用户确认存在的经历/技能
inferred_fact: 系统从简历推断但待确认
denied_fact: 用户明确否认的技能/经历
suggested_rewrite: 基于已有事实的表达优化
unsafe_suggestion: 可能构成编造，禁止自动进入简历
```

### Interview Evidence Intelligence

职责：

- 导入面经、笔试经验、题目、公司流程信息。
- 结构化为公司、岗位、批次、年份、阶段、考点、题目、结果。
- 做高频信息聚合和可信度评分。

项目不提供面经数据库，但可以提供：

- 推荐用户参考的开源项目链接。
- 本地导入格式说明。
- JSON/CSV/SQLite 导入器。
- Connector 示例，不内置第三方数据。

### RAG and Guardrail

职责：

- 混合检索岗位、简历、面经、用户笔记。
- 生成带 citation 的回答。
- 对低可信或无证据信息降级表达。
- 阻止无来源的公司流程、原题、岗位要求断言。

硬规则：

```text
没有证据，不输出确定性结论。
低可信证据，必须标注“样本显示/可能/需确认”。
原题必须关联来源和快照。
岗位要求必须来自 JD/官网/平台页/用户导入材料。
简历优化不得编造经历。
```

### Application Assistant

建议第二阶段做半自动投递，不做全自动批量投递。

合理边界：

- 为某岗位生成投递材料包。
- 自动打开原始投递链接。
- 用户确认后记录投递状态。
- 可选浏览器辅助填表，但每一步由用户确认。

不建议：

- 自动批量提交。
- 自动绕验证码。
- 多账号投递。
- 自动聊天轰炸 HR。

## 推荐数据模型

### Source and Evidence

```sql
sources (
  id text primary key,
  type text,                 -- official_site/job_board/forum/social/user_upload/manual/search
  name text,
  base_url text,
  default_credibility real,
  enabled boolean,
  config_json json,
  created_at datetime,
  updated_at datetime
)

raw_artifacts (
  id text primary key,
  source_id text references sources(id),
  artifact_type text,         -- url/html/pdf/image/text/markdown/screenshot
  source_url text,
  title text,
  original_path text,
  raw_text_path text,
  content_hash text,
  imported_at datetime,
  collected_at datetime,
  license_note text,
  user_visibility text
)

source_snapshots (
  id text primary key,
  artifact_id text references raw_artifacts(id),
  snapshot_type text,         -- html/screenshot/pdf/text
  snapshot_path text,
  content_hash text,
  captured_at datetime
)

evidence_items (
  id text primary key,
  artifact_id text references raw_artifacts(id),
  item_type text,             -- job_post/interview_exp/question/company_process/user_note
  company_id text,
  role_id text,
  title text,
  body_text text,
  metadata_json json,
  published_at datetime,
  credibility_base real,
  credibility_user real,
  created_at datetime
)

evidence_chunks (
  id text primary key,
  evidence_item_id text references evidence_items(id),
  chunk_index integer,
  text text,
  embedding_id text,
  metadata_json json
)
```

### Job

```sql
companies (
  id text primary key,
  canonical_name text,
  aliases_json json,
  industry text,
  metadata_json json
)

roles (
  id text primary key,
  canonical_name text,
  role_family text,
  aliases_json json,
  taxonomy_json json
)

job_posts (
  id text primary key,
  company_id text references companies(id),
  role_id text references roles(id),
  source_id text references sources(id),
  artifact_id text references raw_artifacts(id),
  source_job_id text,
  title text,
  company_name_raw text,
  location text,
  city text,
  salary_text text,
  salary_min integer,
  salary_max integer,
  education text,
  experience text,
  job_type text,              -- fulltime/internship/campus/social/contract
  description text,
  duties_json json,
  requirements_json json,
  nice_to_have_json json,
  skills_json json,
  source_url text,
  posted_at datetime,
  first_seen_at datetime,
  last_seen_at datetime,
  status text,                -- new/interested/applied/interview/offer/rejected/hidden
  content_hash text
)

job_post_versions (
  id text primary key,
  job_post_id text references job_posts(id),
  artifact_id text references raw_artifacts(id),
  version_hash text,
  changed_fields_json json,
  captured_at datetime
)

search_tasks (
  id text primary key,
  name text,
  query_json json,
  connector_ids_json json,
  status text,
  found_count integer,
  imported_count integer,
  error_json json,
  created_at datetime,
  started_at datetime,
  finished_at datetime
)
```

### Resume and Memory

```sql
resumes (
  id text primary key,
  name text,
  artifact_id text references raw_artifacts(id),
  raw_text text,
  profile_json json,
  target_direction text,
  created_at datetime,
  updated_at datetime
)

resume_versions (
  id text primary key,
  resume_id text references resumes(id),
  version_name text,
  content_json json,
  rendered_path text,
  created_at datetime
)

user_profile_memory (
  id text primary key,
  key text,
  value_json json,
  confidence real,
  source text,                -- user_confirmed/system_inferred/imported
  created_at datetime,
  updated_at datetime
)

denied_facts (
  id text primary key,
  fact_type text,
  normalized_value text,
  note text,
  created_at datetime
)
```

### Matching and Reports

```sql
match_reports (
  id text primary key,
  resume_id text references resumes(id),
  job_post_id text references job_posts(id),
  total_score real,
  category_scores_json json,
  hard_gaps_json json,
  skill_gaps_json json,
  evidence_gaps_json json,
  interview_risks_json json,
  matched_evidence_json json,
  recommendations_json json,
  created_at datetime
)

interview_evidence_reports (
  id text primary key,
  company_id text,
  role_id text,
  job_post_id text,
  evidence_item_ids_json json,
  topics_json json,
  process_json json,
  questions_json json,
  confidence_score real,
  user_weighted_score real,
  generated_at datetime
)
```

### User Controls

```sql
credibility_profiles (
  id text primary key,
  name text,
  weights_json json,          -- source_type/freshness/match/evidence/form/user overrides
  is_default boolean,
  created_at datetime,
  updated_at datetime
)

model_settings (
  id text primary key,
  provider text,              -- provider preset id; credentials live outside SQLite
  base_url text,
  model text,
  embedding_model text,
  local_only boolean,
  allow_remote_resume boolean,
  allow_remote_evidence boolean,
  created_at datetime,
  updated_at datetime
)
```

API keys are stored through the operating-system credential store when available. A permission-restricted local secret file is the fallback for environments without a usable keyring. Settings responses expose only configuration state and a masked suffix.

## Credibility 机制

默认分数由系统计算，最终分数由用户权重修正。

基础因素：

- 来源类型：官方招聘站 > 公司官网 > 招聘平台 > 用户上传截图 > 社区面经 > 社交媒体 > 二手整理 > AI 推断。
- 时间新鲜度：近 6 个月 > 近 1 年 > 近 2 年 > 更旧。
- 匹配度：同公司同岗位同批次 > 同公司相近岗位 > 同行业相近岗位。
- 证据形态：URL + snapshot > URL only > snapshot only > pasted text。
- 重复验证：多个独立来源重复出现的信息可信度更高。

用户可调：

- 提升/降低某来源或某平台权重。
- 拉黑来源。
- 对某条证据标记“可信/不可信/过期/与我目标不相关”。
- 为校招/社招、技术/非技术岗位设置不同权重 profile。

回答中必须展示：

```text
结论
证据列表
来源数量和时间范围
可信度
对当前简历/目标岗位的影响
缺失信息
```

## MVP 路线

### Phase 0: 项目骨架和本地配置

- FastAPI backend。
- Vite React frontend。
- SQLite + SQLAlchemy migration。
- 本地文件存储目录：`data/artifacts`, `data/snapshots`, `data/indexes`。
- 模型配置页：OpenAI-compatible 和 Ollama。
- 基础任务系统和日志。

### Phase 1: Evidence-first 导入

- URL 单页导入。
- 文本/Markdown/PDF 导入。
- 截图 OCR 导入。
- Raw Artifact + Snapshot + Evidence Item 数据链路。
- 原文查看和 source/citation UI。

### Phase 2: 岗位搜索和结构化

- Search task UI。
- Job Search Agent：当前优先从用户目标和目标公司列表生成公司官网招聘页采集计划。
- 公司列表管理：公司名、别名、官网 URL、career URL、岗位关键词、启用状态。
- Company career connector：从 career URL 或官网入口发现岗位详情页，低频、有限深度、同源/同站抓取。
- 一个通用公开搜索 connector，用于发现公司官网招聘页、官方岗位详情页、社区招聘帖和面经线索。
- 每个岗位必须保留原始 `source_url`、HTML/文本快照、content_hash、collected_at。
- BOSS/猎聘/智联等招聘平台 connector 预留接口，放到公司官网 MVP 闭环稳定后实现。
- JobPost schema、去重、版本保存。
- 岗位列表、筛选、原链接跳转、快照查看。

### Phase 3: 简历和 Gap Analysis

- 简历上传、解析、用户确认。
- JD requirements 解析。
- Hard Gap / Skill Gap / Evidence Gap / Interview Risk。
- 匹配报告和可追溯 evidence。
- 简历改写建议，但禁止编造。

### Phase 4: 面经/笔试证据聚合

- 用户导入链接/文本/PDF/截图/已有 JSON。
- 结构化：公司、岗位、批次、阶段、考点、题目。
- 高频 topic 聚合。
- Credibility 权重设置。
- RAG answer with citations。

### Phase 5: 半自动投递和简历模板

- Application tracker。
- 针对岗位生成投递材料包。
- HTML/CSS PDF 导出。
- LaTeX 模板作为高级选项。
- 打开原始投递链接，用户手动确认提交。

## 合规和开源边界

建议 README 明确：

- 项目不提供第三方岗位/面经/题库数据库。
- 用户自行配置来源、导入自己有权访问的资料。
- 默认本地保存，不上传简历和证据。
- 不支持绕过验证码、付费墙、登录限制或平台访问控制。
- 不鼓励批量整站抓取。
- 第三方网站内容归其权利人所有，系统仅为个人本地整理和学习使用。

实现上建议：

- 默认低频限速。
- Connector 配置中标明风险等级。
- 对登录态 connector 加显式用户确认。
- 不在仓库中提交采集结果。
- 不提供“下载公共面经库”入口，只提供参考链接和导入格式。

## 许可证注意

- FaceTomato 为 AGPL-3.0，不能直接复制代码进 MIT/Apache 项目，除非接受 AGPL 传染要求。
- Resume-Matcher 为 Apache-2.0，设计思想和部分兼容代码较容易借鉴，但仍需保留许可证声明。
- 多数 MIT 项目可参考实现，但仍应避免直接复制大段代码。
- 当前文档只做架构调研，不包含第三方代码。

## 代码复用策略

本项目的目标是实现可用产品，不是从零证明所有模块。因此参考项目代码可以直接借鉴，但需要按许可证、代码质量、领域适配度和维护成本分级处理。

### 复用等级

```text
Level 0: 只借鉴产品/架构思想
Level 1: 借鉴接口形状、数据模型、模块边界，重新实现
Level 2: 改写小段实现，保留 attribution 和 license note
Level 3: 直接引入依赖或 vendor 代码，必须满足许可证兼容和维护要求
```

默认策略：

- 优先 Level 1：参考模块边界、schema 和流程，然后按本项目证据模型重新实现。
- 对 MIT/Apache-2.0 项目，可在必要时 Level 2/3，但必须在文件头、`NOTICE` 或 `THIRD_PARTY.md` 标注来源。
- 对 AGPL-3.0 项目默认只做 Level 0/1，除非本项目也接受 AGPL-3.0 或该模块完全隔离为外部进程/可选插件，并明确许可证影响。
- 对爬虫类代码，即使许可证允许，也要重写采集边界、限速、用户授权、快照和错误处理，避免直接继承不合适的行为。

### 各参考项目建议复用方式

| 项目 | 建议复用等级 | 说明 |
| --- | --- | --- |
| FaceTomato | Level 0/1 | AGPL-3.0。可参考 JD match schema、服务拆分、RAG optional 设计、runtime config，但不直接复制实现。 |
| mcp-jobs | Level 1/2 | 可参考 MCP tool 定义、搜索/详情接口、TS 服务组织。若复制小段 MIT/ISC 兼容代码，需要确认仓库 license 并标注。 |
| job-search-agent | Level 1/2 | 可参考 Playwright 登录态、scraper 基类、任务表、match 表。平台采集实现建议重写并加入本项目合规边界。 |
| JobSpy | Level 1/2/3 | 可参考 `Scraper` 抽象、`JobPost` schema、多站点统一输出。若作为依赖使用，需隔离海外平台能力和 proxy 相关配置。 |
| Resume-Matcher | Level 1/2 | Apache-2.0。可参考 master resume、模板导出、应用追踪、模型 provider 设计；需要保留 license attribution。 |
| kotaemon | Level 0/1 | 可参考 citation UI、低相关性 warning、RAG 设置项；整体框架偏重，不建议直接嵌入。 |
| localrag | Level 1/2 | 可参考 Ollama + Qdrant + MarkItDown 的本地 RAG 链路，按本项目 evidence/chunk schema 重写。 |
| JD Lens | Level 1/2 | 可参考截图 OCR、简历脱敏、规则词库 + LLM 混合解析。macOS Vision OCR 需要替换为跨平台 OCR。 |

### Attribution 规范

如果直接复制、改写或明显移植某个项目的代码，应满足：

```text
1. 在被改写文件头部标注 "Adapted from ..."
2. 在 THIRD_PARTY.md 记录项目名称、URL、license、使用范围
3. 保留原许可证要求的版权声明
4. PR/commit message 说明参考来源
5. 不复制第三方项目内的数据、截图、面经库、题库或用户内容
```

建议新增 `THIRD_PARTY.md`，格式：

```markdown
# Third Party Notices

## Project Name

- Source: https://github.com/owner/repo
- License: MIT / Apache-2.0 / AGPL-3.0 / ...
- Usage: Inspired by / adapted schema / vendored module / dependency
- Files:
  - path/to/file.py
- Notes:
  - No third-party dataset is included.
```

### 实现时的实用原则

- 可以直接参考可靠代码，但必须让它服从本项目的核心约束：evidence-first、local-first、user-controlled、no fabrication。
- 采集器不能只返回结构化岗位，还必须返回 raw artifact、snapshot、source metadata 和 content hash。
- RAG 不能只返回文本片段，还必须返回 evidence item 和 snapshot citation。
- 简历优化不能复用“自由生成 tailored resume”的 prompt，需要加入事实约束和用户确认。
- 平台 connector 即使复用代码，也必须默认限速、可暂停、可配置、可禁用。

## 建议优先借鉴的具体模式

- FaceTomato：JD match schema、requirement-level evidence、runtime model config。
- mcp-jobs：`search_job` / `job_detail` 两个工具边界。
- ai-job-scraper：公司列表 + career URL 管理、公司官网优先采集、content hash 同步、max jobs per company 限制、SQLite FTS 搜索。
- job-search-agent：scrape task、platform login state、jobs/matches 数据模型。
- JobSpy：统一 `Scraper` 抽象和 `JobPost` 输出 schema。
- Resume-Matcher：master resume、resume version、模板导出和 application tracker。
- kotaemon：citation UI、低相关性 warning、RAG 设置 UI。
- localrag：Ollama + Qdrant/LanceDB + MarkItDown 的 local-first 文档链路。
- JD Lens：截图 OCR fallback、简历脱敏、规则词库 + LLM 的混合解析。

## 不应借鉴的模式

- 默认分发第三方面经数据库。
- 把 AI 输出当事实保存，且没有 evidence id。
- 用一个总分替代可解释 gap。
- 以“自动批量投递”为主功能。
- 鼓励 proxy/绕风控/绕验证码。
- 只做聊天记忆，不做结构化 memory。
- 对简历优化不区分真实经历、推断经历和编造经历。

## 下一步建议

1. 确定项目名称、许可证和 README 合规边界。
2. 创建 backend/frontend 基础工程。
3. 先实现 Evidence Store 和 Source Connector 接口，而不是先写某个平台爬虫。
4. 完成 URL/text/PDF/image 四类导入，打通 artifact -> evidence -> citation。
5. 再接岗位搜索 connector 和简历 gap analysis。
6. 为每个 AI 输出建立 schema 和 evidence requirement，防止后续模块失控。
