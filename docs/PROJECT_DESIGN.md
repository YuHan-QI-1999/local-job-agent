# 项目整体设计

本文是本项目后续设计、编码和 goal 模式持续开发的主参考文档。`ARCHITECTURE_RESEARCH.md` 记录参考项目调研；本文记录我们自己的产品边界、架构原则、模块结构、数据模型方向和实现路线。

## 项目定位

本项目是一个开源、本地优先、可扩展的 AI 求职情报 Agent。

它的目标不是只做“粘贴 JD + 简历分析”，也不是替用户编造答案或绕过平台限制，而是尽量模拟一个认真求职者会做的重复工作：明确目标、去多个渠道搜索、筛选岗位、保存证据、分析匹配差距、搜集笔试面试情报、生成准备建议，并在投递等关键节点交给用户确认。

核心产品定义：

```text
用户目标
  -> 搜索计划
  -> 多平台执行
  -> 岗位采集和快照保存
  -> 去重和初筛
  -> 简历-岗位匹配分析
  -> 公司/岗位笔试面试情报聚合
  -> 准备建议和投递材料
  -> 用户确认关键动作
```

系统最终帮助用户在本地构建一个可追溯、可更新、可解释、用户可控的求职情报库。

核心能力：

- 像人工求职一样批量搜索、筛选和采集相关岗位。
- 支持社招、校招、实习、全岗位范围，并允许用户配置岗位目标、城市、薪资、经验、学历、行业、公司规模、融资阶段、工作制、远程/现场等筛选条件。
- 保存原始链接、页面快照、文件快照、正文和内容 hash。
- 结构化岗位 JD、公司、岗位族、技能要求和招聘条件。
- 解析用户简历并维护可编辑的用户画像和简历版本。
- 分析简历与岗位的匹配度、差距和面试风险。
- 导入用户自行提供的面经、笔试、截图、PDF、网页、Markdown、文本等证据。
- 基于证据做 RAG 检索和带引用的情报总结。
- 允许用户调整来源可信度权重。
- 支持本地模型、本地 embedding、本地向量库和 OpenAI-compatible 远程模型。
- 后续支持半自动投递辅助和简历导出。

项目不提供或分发第三方面经数据库、岗位数据库、题库数据库。用户自行配置来源、导入资料并在本地使用。

## 求职流程自动化边界

项目要替用户减少重复劳动，但关键节点仍由用户确认。

可以自动化：

- 根据用户目标生成多平台搜索计划。
- 在用户本地授权浏览器中打开招聘平台、执行搜索、翻页和详情页采集。
- 对岗位做去重、结构化、过期/重复/低相关标记和优先级排序。
- 根据简历和岗位证据生成匹配度、gap、面试风险和准备建议。
- 搜集用户配置来源中的公司/岗位笔试面试信息，展示原始链接和快照。
- 为某个岗位生成简历改写建议、投递材料包和沟通草稿。

必须用户确认：

- 远程模型发送简历或证据。
- 将 inferred fact 变成 confirmed fact。
- 简历改写进入正式版本。
- 投递、发送消息、上传附件、提交表单。
- 遇到登录、验证码、风控、安全验证时继续采集。

不做：

- 绕过验证码、登录限制、付费墙或平台风控。
- 自动注册、多账号批量操作。
- 全自动批量投递。
- 自动骚扰 HR。
- 默认分发第三方岗位库、面经库或题库。

## 设计原则

### Evidence First

所有关于岗位、公司流程、笔试题型、面试高频问题、简历 gap 的结论都必须能追溯到证据。

每条 AI 输出尽量关联：

```text
source_url
snapshot_id
artifact_id
evidence_item_id
chunk_id
published_at / collected_at
credibility_score
```

没有证据时，系统只能说资料不足，不能编造确定结论。

### Local First

默认数据保存在用户本地：

```text
简历
岗位快照
面经材料
RAG 索引
匹配报告
用户记忆
```

远程模型是可选项。用户启用远程模型时，需要明确知道哪些数据会被发送。

### User Controlled

用户可以控制：

- 数据源启用/禁用。
- 来源可信度权重。
- 本地/远程模型。
- 是否允许发送简历给远程模型。
- 是否保存快照。
- 是否删除某个来源、证据、简历、索引。
- 哪些事实被确认，哪些事实被否认。

### No Fabrication

系统不能：

- 编造用户经历。
- 编造公司流程。
- 编造原题。
- 把低可信面经说成确定事实。
- 把 AI 推断当作原始证据。

简历优化必须分成：

```text
可直接改写：基于用户已确认事实
需要确认：可能做过但证据不足
禁止添加：没有依据，可能构成编造
```

### Connector Based

所有数据来源都通过 connector 接入。Connector 统一输出 Raw Artifact、Snapshot、Evidence Item 或 Structured Job。

新增数据源不应该改动核心业务，只需要新增 connector 和 parser。

### Modular and Replaceable

模块边界必须清楚：

- 采集不负责分析。
- 证据库不负责业务结论。
- RAG 不负责伪造来源。
- Matching 不直接读取平台页面，只读取结构化岗位和证据。
- Credibility 独立于 RAG 和 Matching。
- LLM provider 可以替换。
- Vector store 可以替换。

## 推荐项目结构

```text
backend/
  app/
    api/
      routes/
    core/
      config.py
      paths.py
      logging.py
    db/
      models.py
      session.py
      migrations/
    connectors/
      base.py
      web/
      job_boards/
      company_sites/
      documents/
      ocr/
      interview_sources/
    evidence/
      artifacts.py
      snapshots.py
      items.py
      citations.py
      service.py
    jobs/
      schemas.py
      parser.py
      dedup.py
      versioning.py
      taxonomy.py
    resumes/
      schemas.py
      parser.py
      profile.py
      versions.py
      export/
    matching/
      jd_requirements.py
      gap_analysis.py
      scorer.py
      reports.py
    interview/
      parser.py
      topics.py
      reports.py
    rag/
      chunking.py
      embeddings.py
      retriever.py
      generator.py
      guardrails.py
      vector_stores/
    credibility/
      scoring.py
      weights.py
      profiles.py
    applications/
      tracker.py
      assistant.py
    llm/
      base.py
      openai_compatible.py
      ollama.py
      structured_output.py
      prompts/
    tasks/
      runner.py
      models.py
    storage/
      file_store.py
      hash.py
    schemas/
  tests/

frontend/
  src/
    app/
    api/
    components/
    features/
      evidence/
      jobs/
      resumes/
      matching/
      interview/
      rag/
      credibility/
      applications/
      settings/
    lib/

data/
  artifacts/
  snapshots/
  indexes/
  exports/

docs/
reference/
THIRD_PARTY.md
ARCHITECTURE_RESEARCH.md
```

## 核心模块

### Source Connectors

Connector 是所有外部资料进入系统的入口。

统一接口方向：

```python
class SourceConnector:
    name: str
    source_type: str
    risk_level: str

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        ...

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        ...

    async def parse(self, artifact: RawArtifact) -> list[EvidenceItem]:
        ...
```

Connector 类型：

```text
web_page_connector
company_career_connector
job_board_connector
boss_zhipin_connector
liepin_connector
zhaopin_connector
qianchengwuyou_connector
lagou_connector
nowcoder_jobs_connector
shixiseng_connector
campus_career_connector
search_engine_connector
wechat_article_connector
nowcoder/interview_connector
pdf_connector
image_ocr_connector
html_snapshot_connector
manual_text_connector
markdown_connector
browser_operator_connector
browser_extension_connector
```

MVP 至少支持：

- URL 单页导入。
- 批量岗位搜索任务。
- 公司官网招聘页作为第一优先 connector：用户维护目标公司列表和 career URL，系统自动发现岗位详情页、保留原网址、保存快照并解析 `JobPost`。
- 公开搜索/搜索 API connector 作为公司官网发现入口：根据公司名、岗位关键词、城市等条件发现官方招聘页和岗位详情页候选。
- BOSS、猎聘、智联等招聘平台 connector 暂不作为当前 MVP 第一优先，但接口要预留条件表单、搜索 URL 兜底和当前页采集三种模式。
- PDF/Markdown/Text 导入。
- 截图 OCR 导入。

### Job Search Agent

`Job Search Agent` 是岗位采集的上层编排模块，不等同于某一个爬虫。

职责：

- 接收用户求职目标和筛选条件。
- 生成跨平台搜索计划。
- 选择可用 connector。
- 控制采集频率、页数、暂停/恢复和错误处理。
- 把搜索结果交给 Evidence Store 和 Job Intelligence。
- 将需要用户介入的节点暴露给 UI，例如登录、验证码、搜索条件确认、投递确认。

典型渠道：

```text
公司官网招聘页
高校就业网
地方人才网
国企央企招聘网站
微信公众号招聘文章
GitHub / V2EX / 掘金 / 知乎等社区招聘信息
BOSS 直聘
猎聘
智联招聘
前程无忧
拉勾
牛客招聘
脉脉招聘
实习僧
应届生求职网
```

公司官网招聘页 MVP 输入模式：

```text
目标公司列表:
  用户维护公司名、官网、career URL、别名、关注岗位关键词。

官网发现模式:
  系统基于公司名和关键词，通过公开搜索或站内链接发现 career/join-us/jobs/social-recruitment/campus-recruitment 页面。

Career URL 模式:
  用户直接提供公司招聘入口 URL。

岗位详情 URL 模式:
  用户直接提供岗位详情 URL。
```

公司官网招聘页采集流程：

```text
目标公司列表
  -> 发现 career 入口
  -> 低频抓取同源招聘页
  -> 抽取岗位详情链接
  -> 保留每个岗位的原始 source_url
  -> 保存 HTML/文本快照和 content_hash
  -> 解析 JobPost
  -> 去重、版本更新、下架/过期标记
```

招聘平台 connector 的后续输入模式分三类：

```text
条件表单模式:
  用户在本软件里填写关键词、城市、薪资、经验、学历、行业等条件。
  系统将条件映射为平台搜索参数或浏览器操作步骤。

搜索 URL 模式:
  用户已经在平台筛好条件，直接粘贴搜索结果页 URL。
  这是参数变化、特殊筛选和平台适配失败时的兜底入口。

当前页采集模式:
  用户已经在浏览器打开搜索页或详情页，系统采集当前页。
  适合登录态、验证码、风控较强的平台。
```

BOSS 直聘的后续目标：

```text
BOSS 条件表单
  -> 生成 BOSS 搜索条件
  -> 打开本地授权浏览器
  -> 用户手动登录/处理验证码
  -> 自动搜索、翻页、采集岗位卡片
  -> 进入岗位详情页
  -> 保存 source_url、HTML 快照、截图、正文、content_hash
  -> 解析 JobPost
```

实现边界：

- 不绕验证码。
- 不伪装成批量攻击流量。
- 默认低频、有限页数、可暂停。
- 采集前展示将访问的平台和预计页数。
- 平台参数变化时允许用户直接粘贴 URL 或采集当前页。
- connector 必须保留原始链接和快照，不能只返回结构化字段。
- 当前 MVP 即使先做公司官网，也必须沿用同一条证据链：source_url、snapshot、raw_text、content_hash、collected_at。

### Evidence Store

Evidence Store 是系统最重要的基础设施。

职责：

- 保存原始文件和页面快照。
- 保存正文抽取结果。
- 保存来源 metadata。
- 支持 hash 去重。
- 支持 evidence -> snapshot -> source 回溯。
- 支持删除和重新索引。

对象层级：

```text
Source
  -> RawArtifact
    -> SourceSnapshot
    -> EvidenceItem
      -> EvidenceChunk
```

### Job Intelligence

职责：

- 结构化岗位。
- 去重。
- 版本对比。
- 公司和岗位实体归一。
- 状态跟踪。
- 对批量搜索结果做人工求职式初筛：硬条件不符、明显重复、疑似过期、低相关、已投递、已忽略。
- 根据用户偏好生成岗位优先级，例如城市、薪资、行业、公司类型、技术栈、通勤/远程、校招/社招。

核心输出：

```text
StructuredJob
JobPost
JobPostVersion
Company
Role
JobRequirement
```

Gap analysis 不能直接依赖原始网页，而是依赖 `JobPost` 和背后的 `EvidenceItem`。

### Resume Intelligence

职责：

- 简历上传和解析。
- 用户画像结构化。
- 简历版本管理。
- 简历优化建议。
- PDF/HTML/LaTeX 导出。

需要维护事实类型：

```text
confirmed_fact
inferred_fact
denied_fact
```

`denied_fact` 很重要：如果用户说不会 Kafka，后续系统不能再建议把 Kafka 加进简历。

### Matching and Gap Analysis

Gap 类型：

```text
Hard Gap: 学历、年限、城市、身份等硬条件
Skill Gap: 技术栈、工具、业务领域缺口
Evidence Gap: 用户可能具备，但简历没有证据
Interview Risk: 面经/岗位显示高频追问，但用户准备不足
```

输出应该包含：

```text
总览
分项评分
高风险缺口
中风险缺口
低风险缺口
匹配证据
岗位证据
简历证据
建议动作
禁止编造提醒
```

### Interview Evidence

项目不提供面经数据库，但支持用户导入和索引自己的资料。

输入：

```text
链接
网页快照
PDF
截图 OCR
Markdown
纯文本
已有 JSON/CSV/SQLite
```

结构化字段：

```text
company
role
department
batch
year
candidate_type: campus/social/intern
stage: written/first_round/second_round/hr
topics
questions
process
result
source_url
snapshot_id
published_at
```

### RAG

RAG 只检索 `EvidenceChunk`，回答必须带 citation。

检索目标：

- 岗位 JD。
- 面经/笔试信息。
- 用户笔记。
- 简历事实。
- 匹配报告。

回答约束：

```text
无证据：不做确定结论
低可信证据：降级语气
多来源重复：提升可信度
过期证据：明确时间范围
原题展示：必须关联来源
```

### Credibility

默认可信度由系统计算，用户可调权重。

因素：

```text
source_type
freshness
same_company_same_role
same_batch
has_url
has_snapshot
is_user_uploaded
cross_source_repetition
user_override
```

Credibility 不应该写死在 RAG prompt 里，应作为独立模块计算，并作为 metadata 提供给 RAG 和 UI。

### Application Assistant

半自动投递可以做，但必须保持“准备到最后一步，提交由用户确认”的边界。

允许：

- 投递状态管理。
- 针对岗位生成材料包。
- 自动打开原始投递链接。
- 自动识别投递入口。
- 辅助填表和生成打招呼语，每一步用户确认。
- 记录投递时间、使用的简历版本、沟通记录和后续提醒。

不做：

- 自动批量提交。
- 绕验证码。
- 绕付费墙。
- 多账号投递。
- 自动骚扰 HR。

## 数据流

### 岗位采集

```text
User Target
  -> Job Search Agent
  -> Search Plan
  -> Platform Connector / Search Engine Connector / Company Career Connector
  -> Local Authorized Browser or HTTP Fetch
  -> SearchResult
  -> Detail Page Fetch
  -> RawArtifact
  -> SourceSnapshot
  -> Text Extraction
  -> EvidenceItem(job_post)
  -> Job Parser
  -> JobPost
  -> Dedup/Versioning
  -> RAG Chunking
```

搜索计划示例：

```text
目标: Java 后端 / 上海 / 社招 / 20-35k / 非外包 / 偏 AI 或中大型公司

计划:
  - BOSS: Java 后端、后端开发、Java 工程师
  - 猎聘: 高级 Java、后端架构、服务端开发
  - 牛客: Java 社招、后端社招、目标公司招聘
  - 公司官网: 目标公司 career 页面
  - 面经来源: 公司名 + 岗位名 + 面试 / 笔试 / 一面 / 二面
```

### 简历匹配

```text
Resume Upload
  -> RawArtifact
  -> Resume Parser
  -> Resume Profile
  -> User Confirmation
  -> JD Requirements
  -> Gap Analysis
  -> Match Report
  -> Evidence-linked Recommendations
```

### 面经/笔试情报

```text
User Import / Connector Fetch
  -> RawArtifact
  -> EvidenceItem(interview_exp/question/process)
  -> Topic Extraction
  -> Credibility Scoring
  -> RAG Chunking
  -> Evidence Report
```

## MVP 路线

### Phase 0: 基础工程

- Backend FastAPI。
- Frontend Vite React。
- SQLite + SQLAlchemy。
- 本地文件存储。
- `THIRD_PARTY.md`。
- 基础设置页。

### Phase 1: Evidence Store

- Source、RawArtifact、Snapshot、EvidenceItem、EvidenceChunk。
- URL/Text/PDF/Image 导入。
- 原文和快照查看。
- hash 去重。

### Phase 2: 岗位搜索

- Search Task。
- 通用网页 connector。
- Job Search Agent：根据用户目标生成搜索计划，当前优先公司官网招聘页。
- 目标公司列表管理：公司名、别名、官网、career URL、关注岗位关键词、启用/禁用状态。
- 公司官网招聘页 connector：从 career URL 或官网入口发现岗位详情页，限制同源/同站低频抓取。
- 通用公开搜索 connector 或可配置搜索 API connector：用于发现公司官网招聘页和官方岗位详情页候选。
- 每个岗位必须保留原始 `source_url`，并保存 HTML/文本快照、content_hash、collected_at。
- BOSS/猎聘/智联等平台 connector 预留接口，放到公司官网 MVP 闭环稳定后实现。
- JobPost schema。
- 岗位列表、筛选、去重、详情页、原链接跳转、快照查看。

### Phase 3: 简历和匹配

- 简历导入。
- 简历结构化。
- JD requirements 解析。
- Gap analysis。
- 匹配报告 UI。

### Phase 4: 面经和 RAG

- 面经/笔试资料导入。
- Topic extraction。
- RAG 检索。
- Citation answer。
- Credibility 权重设置。

### Phase 5: 简历导出和投递助手

- Resume version。
- HTML/CSS PDF 导出。
- LaTeX 模板可选。
- Application tracker。
- 半自动投递材料包。

## 代码复用规则

参考项目代码可以借鉴或改写，但必须可维护、可扩展、许可证清楚。

复用等级：

```text
Level 0: 只借鉴产品/架构思想
Level 1: 借鉴接口、模型、模块边界，重新实现
Level 2: 改写小段实现，保留来源标注
Level 3: 直接引入依赖或 vendor 代码，必须确认许可证兼容
```

默认策略：

- FaceTomato: AGPL，默认 Level 0/1。
- JobSpy: 可参考 Scraper 和 JobPost，必要时 Level 2/3。
- job-search-agent: 可参考 Playwright 登录态、任务和 scraper 结构，采集实现按本项目边界重写。
- mcp-jobs: 可参考 MCP tool 边界。
- Resume-Matcher: 可参考 master resume、模板、应用追踪和 provider 设置。
- kotaemon/localrag: 可参考 citation RAG 和 local-first 模型链路。
- JD Lens: 可参考截图 OCR、脱敏和规则 + LLM 混合解析。

如果改写或移植代码：

```text
1. 文件头标注 Adapted from。
2. THIRD_PARTY.md 记录来源、license、使用范围。
3. 不复制第三方数据、题库、面经库或用户内容。
4. 保留原许可证要求的版权声明。
```

## 合规边界

默认支持：

- 用户提供 URL。
- 用户上传文件。
- 用户上传截图。
- 公开页面低频抓取。
- 用户本地登录态下的个人使用。
- 保存本地快照。

谨慎支持：

- 招聘平台搜索。
- 需要登录的平台页面。
- 批量链接抓取。
- 社区面经检索。

不支持：

- 绕验证码。
- 绕付费墙。
- 自动注册/多账号。
- 大规模整站抓取。
- 默认分发第三方数据库。

## 后续开发准则

每次新增功能前先回答：

```text
这个功能进入哪个模块？
输入输出 schema 是什么？
是否保存 RawArtifact/Snapshot？
AI 输出是否有 evidence citation？
是否影响用户隐私？
是否需要用户确认？
是否有第三方代码来源需要标注？
```

每次完成一个模块，至少补齐：

```text
API schema
DB model
service 层
基础测试
UI 最小闭环
文档更新
```

这个项目可以长期扩展，但核心约束不能变：可追溯、本地优先、用户可控、模块化、不编造。
