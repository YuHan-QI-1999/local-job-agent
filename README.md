# 本地求职情报 Agent

这是一个开源、本地优先的半自动求职助理。用户确认求职方向和关键词后，它可以组织每日岗位搜索、汇总需要人工确认的浏览器任务，并为感兴趣的岗位自动串联简历匹配、面经搜集和准备建议。

项目设计主文档见 [docs/PROJECT_DESIGN.md](docs/PROJECT_DESIGN.md)，实现进度见 [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md)。README 需要随着功能变化持续维护。

## 当前 MVP 能力

- 本地 FastAPI 后端 + SQLite 数据库。
- React 前端工作台。
- 证据优先的数据模型：每条岗位、面经、笔记、文件导入都会保存本地 raw artifact、snapshot、content hash 和 source URL。
- 批量岗位采集：
  - 用户提供岗位详情 URL 批量导入。
  - 用户提供公开招聘列表/搜索页 URL，系统提取疑似岗位链接并批量导入。
  - 用户提供公司招聘页入口，系统做同源、限量、关键词过滤的岗位发现。
- 支持 URL、文章 URL、招聘平台 URL、面经 URL、文本、Markdown、HTML、PDF、图片 OCR、JSON、CSV 导入。
- 结构化岗位 JD、岗位版本、原文查看、快照查看、去重和版本记录。
- 简历导入、简历事实确认/否认、版本 diff、简历和岗位匹配度/gap 分析。
- 面经/笔试材料结构化、可信度权重、RAG 引用检索、准备建议。
- 本地模型/远程模型隐私开关，默认 local-first。
- SQLite 本地向量检索，支持 local hash embedding，也可接 Ollama、LM Studio 或 OpenAI-compatible embedding endpoint。
- Application tracker、投递材料包、Markdown/HTML/LaTeX/PDF 简历草稿导出、优化建议、提醒事项。
- 半自动投递辅助：只生成手动步骤和本地预填说明，不自动提交表单。
- 本地 task worker，可恢复中断的批量任务。

本项目不内置、不分发第三方岗位数据库、面经数据库或题库。用户需要自行配置来源或导入资料，并在本地使用。

## 环境要求

必需：

- Windows 10/11、macOS 或 Linux。
- Python 3.11 或更高。
- Node.js 20 或更高，建议同时安装 npm。
- Git 可选，但建议用于管理项目代码。

Windows PowerShell 注意：

- 如果 `npm run ...` 被执行策略拦截，可以使用 `npm.cmd run ...`。
- 后端命令示例默认使用 Windows 路径；macOS/Linux 把 `.venv\Scripts\activate` 换成 `source .venv/bin/activate`。

可选能力依赖：

- PDF 文本提取：`pypdf`。
- 图片 OCR：`Pillow`、`pytesseract`、本机 Tesseract OCR 程序。
- PDF 简历导出：`weasyprint` 或本机 `wkhtmltopdf`。
- 本地 embedding/LLM：Ollama 或 LM Studio。

## 安装后端

从项目根目录进入后端：

```powershell
cd "E:\my project\job\backend"
python -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e .
```

安装可选能力：

```powershell
pip install -e ".[pdf]"
pip install -e ".[ocr]"
pip install -e ".[pdf-export]"
pip install -e ".[all-extractors]"
```

开发和测试依赖：

```powershell
pip install -e ".[dev]"
```

## 安装前端

```powershell
cd "E:\my project\job\frontend"
npm install
```

如果 PowerShell 拦截 npm 脚本：

```powershell
npm.cmd install
```

## 运行项目

启动后端：

```powershell
cd "E:\my project\job\backend"
.\.venv\Scripts\activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

启动前端：

```powershell
cd "E:\my project\job\frontend"
npm.cmd run dev
```

打开：

```text
http://127.0.0.1:5173
```

后端健康检查：

```text
http://127.0.0.1:8000/health
```

## 运行本地任务 Worker

批量采集任务由 API 创建，FastAPI background task 会立即执行。若本地服务中断，可以用 worker 恢复未完成任务。

运行一轮后退出：

```powershell
cd "E:\my project\job\backend"
.\.venv\Scripts\activate
python -m app.tasks.worker --once
```

持续轮询恢复：

```powershell
python -m app.tasks.worker --interval 10
```

如果已通过 `pip install -e .` 安装脚本入口，也可以运行：

```powershell
local-job-agent-worker --once
```

## 批量搜索岗位怎么用

当前 MVP 支持三种低风险批量方式：

1. 岗位详情 URL 批量导入  
   在前端的批量 URL 任务中选择 `Job board URL`，每行填一个岗位详情页 URL。

2. 公开招聘列表/搜索页发现  
   在 `Job board listing discovery` 中填写公开列表页或搜索结果页 URL，例如公司公开职位列表、招聘平台的公开搜索页。系统只从用户提供的页面中提取同源疑似岗位链接，并按 `Max results` 限量导入。

3. 公司招聘页发现  
   在 `Company career discovery` 中填写公司官网招聘入口，例如 `/careers`、`/jobs`。系统只跟同源链接，并用关键词过滤。

合规边界：

- 不默认整站抓取。
- 不绕验证码、登录墙、付费墙或反爬限制。
- 不自动注册、登录或批量投递。
- 每条导入内容都保存本地来源、原文和快照，方便回溯。

## 懒人模式怎么用

默认前端围绕一条简化流程组织：

1. **确认求职方向**：可以直接说“想在上海或杭州找 1-3 年经验的后端全职社招岗位，优先中型公司，不考虑外包”，系统用本地规则或用户配置的 AI 把它整理成可编辑的岗位、城市、经验、求职类型、职位性质、公司规模和排除词；用户仍可逐项修改并锁定核心岗位词。
2. **开始今天的搜索**：系统自动生成搜索表达式、建立内部搜索计划，并安排公开来源和已登录招聘平台任务。严格、平衡和探索三种搜索模式由用户控制。
3. **处理必要动作**：登录、验证码、筛选确认和页面变化集中出现在“今日行动”，其他内部任务默认隐藏。
4. **判断岗位**：推荐页主要提供“感兴趣”和“不合适”；不合适原因保存在本地，用于后续改进推荐边界。
5. **自动建立岗位项目**：感兴趣后自动选择最合适的本地简历，生成匹配与准备报告、关联已有面经，并在信息充分时创建面经搜集任务。
6. **每天本地值班**：可以为每个求职方向设置执行时间和来源。只有本地后端正在运行时才会到点执行；关闭程序后任务暂停，不依赖项目方服务器。
7. **逐题练习**：系统把真实面经问题、匹配风险和准备重点整理成回答卡，回答草稿和“未准备 / 练习中 / 已掌握”状态都保存在本地。
8. **面试后回流**：用两分钟记录实际问题、表现和缺口。实际问题会自动加入该岗位的练习列表，复盘作为私有本地证据保留。

### 怎么提高匹配精度

推荐先检查全部本地岗位，再按筛选条件和历史反馈排序。官网搜索优先使用岗位词，工作地点、招聘类型优先采用页面标注的字段。多城市岗位可以命中任一目标城市。旧记录在读取时重新识别明确标注的字段，原文与历史快照保持不变。

- **严格搜索**要求标题命中核心岗位，支持“后端开发”和“服务端研发”等常见写法。
- **平衡搜索**还接受已确认的别名。对于“Python 后端”这样的复合条件，可以由标题确认后端方向、详情确认 Python。
- **探索搜索**允许仅在描述中提到目标方向，或标题命中探索词的岗位排在后面，并标明匹配依据。
- **必须包含**中的词需要全部命中。把可选技能放入优先条件。Java 和 JavaScript、Go 和 Django 分开匹配。
- **历史岗位**单独列出超过 45 天且申请表验证仍有效的匹配记录。时间优先取发布日期，缺失时取最近一次发现时间。推荐和历史岗位默认各展示前 100 条。
- **全部收录**和**已忽略**可按城市和多个关键词搜索，空格分隔的词须全部命中，标题匹配优先，每页 30 条。这里保留历史记录，也可查看不符合推荐条件的岗位。

### 检查申请入口

选择包含具身智能、医疗器械、制造业的求职方向，首次更新时会从本地行业目录生成公司池。这三个行业共 31 家，20 家支持自动采集，其余提供招聘网站供人工查看。可在“目标行业”追加“跨行业AI应用”，再覆盖 15 家公司。目录生成、受支持的官网检索与申请检查都无需模型 API。动态页面需要 Chrome 或 Playwright Chromium。

[三城校招清单](reports/campus-cities/index.html)可在本地浏览器中筛选，也可查看[岗位与核验截图](reports/campus-cities/README.md)。这份快照独立于岗位库。智元机器人和蔚来按招聘方向切换校招或实习入口。仅选校招时，检索会排除招聘项目或标题标明的实习，并检查标题与任职要求中的毕业届别冲突。

1. 在“岗位推荐”点击“更新岗位”。切换到“待验证”，按当前方向查看候选和匹配理由。可逐条验证，或每次顺序检查最多 5 条。
2. 检查器使用独立匿名会话核对招聘主体、标题、职位编号和表单字段。仅对已接入的站点尝试打开申请入口，遇到登录、验证码或一键投递即停止。不会填写或提交简历。
3. “推荐”默认仅展示近期匹配、可在新会话复现申请表且验证未满 24 小时的岗位。推荐为空时，可看“待验证”和“需登录”。登录后的可投情况需要本人确认。入口验证和个人投递进度独立。
4. 页面区分来源、岗位详情和申请入口。同页表单可共用一个稳定地址。下线、跳错职位或收到“链接有误”反馈时移出推荐。内容更新或验证过期后可重新验证。

接口支持 `POST /jobs/{job_id}/verify-application`、`POST /jobs/{job_id}/report-broken`。使用 `GET /jobs/{job_id}` 读取后台检查结果。`GET /jobs` 可传 `application_status=pending|login_required|invalid|verified`。以上路径均相对于 `/api`。详见[多轮实测及复现方法](reports/application-checks/README.md)。

在面试准备的“证据检索”中，“仅已导入面经”只搜索 `interview_exp` 类型的资料，始终使用本地关键词检索。“全部资料”沿用当前检索设置。本地检索按关键词覆盖率、词在库中的稀有程度、连续短语和标题排序，摘录会定位到命中片段。可用“Redis 缓存一致性”这样的组合词提问。

求职方向页可以展开查看系统实际会使用的搜索表达式。重点岗位总览提供投递前准备度检查和岗位作战摘要，分别整理当前优势、主要风险、优先准备内容和可练习问题。

搜索计划、浏览器配对、原始运行步骤和手动导入仍保留在高级区域，便于诊断和特殊来源补充。

公开网页搜索使用本地或用户自有的 SearXNG-compatible endpoint（默认 `http://127.0.0.1:8080`）。系统通过公开搜索发现官方岗位或 Career 入口，并对公司招聘站做同源、限深、限页、低频采集。

自动发现的岗位和手动导入岗位使用同一条证据链：原始 HTML、本地文本、snapshot、source URL、content hash 和采集时间。

BOSS、猎聘和智联提供条件表单、搜索 URL、当前页采集三种浏览器任务模式，由本地扩展在用户已登录的标签页中执行。BOSS 条件模式固定进入岗位搜索页，从当前页面动态读取筛选名称和选项，再用求职方向中的同名值进行匹配；不依赖易变的内部数字参数。需要确认条件、登录、验证码或风控处理时，步骤会停在 `waiting_user`，不会绕过平台限制。

## 目标岗位工作流

在“找岗位”中把感兴趣的岗位加入“目标岗位”后，每个岗位都有一份独立作战档案：

1. 选择针对该岗位使用的简历，生成可追溯的匹配、硬条件缺口和面试风险分析。
2. 以“公司 + 岗位及别名 + 面经/笔试/面试阶段”生成数量受限的牛客检索词。
3. 由本地浏览器扩展在用户已登录的牛客页面完成搜索、有限翻页和可见详情采集；登录、验证码和搜索确认始终交还用户。
4. 把采集到的面经按同公司同岗位、相邻岗位、同公司或同岗位分级关联，抽取流程、主题和问题样本，并保留原文链接。
5. 将 JD 缺口、简历证据和面经高频问题合并为该岗位的准备计划，并生成可编辑的逐题回答卡。
6. 面试后记录实际问题、表现和下一步，让复盘回到同一个岗位的练习上下文，再衔接后续轮次和投递进度。

面试情报页会显示“同公司同岗位样本、明确面试阶段、可练习问题”的覆盖分数和缺口。点击“开始搜集面经”后，会依次确认搜索范围、说明本轮来源、检查扩展与登录步骤，再创建浏览器任务；不再要求用户从内部任务状态猜下一步。

目标岗位只是“重点关注”，不会自动创建投递记录，也不会替用户发送消息或投递。

每日值班是进程内的本地调度：后端需要保持运行。浏览器通知必须由用户在方向页主动授权，仅用于提示本机 `waiting_user` 动作；项目不会接入外部推送服务器。

## 已登录浏览器采集

项目包含一个无需构建的 Manifest V3 扩展，目录为 `browser-extension/`。它可以在用户已经登录的 Chrome/Edge 标签页中执行当前页采集、搜索 URL 有限翻页，以及条件表单关键词预填。

安装步骤：

1. 启动后端和前端。
2. Chrome 打开 `chrome://extensions`；Edge 打开 `edge://extensions`。
3. 开启“开发者模式”，选择“加载已解压的扩展”，目录选项目的 `browser-extension` 文件夹。
4. 首次使用时，在前端岗位推荐页生成“扩展连接口令”。
5. 打开扩展弹窗，粘贴本地 API 地址和连接口令，点击“保存并验证”。连接信息会长期保存在扩展本地，后续执行任务无需重复填写；只有重装扩展、清除扩展数据或主动解除连接时才需重新连接。
6. 打开并登录 BOSS、猎聘或智联，在前端执行带平台步骤的 Search Plan，或创建“当前页采集任务”；面经搜集则打开并登录牛客。
7. 保持对应平台标签页为当前标签，在扩展中点击“执行下一个任务”。

运行边界：

- 扩展不读取、导出或上传 Cookie、密码和浏览器凭据。
- 条件表单模式会预填关键词，并按招聘页面当前可见选项尝试匹配城市、经验、学历、求职类型、职位性质和公司规模；随后暂停，由用户检查并手动开始搜索。
- 登录、验证码、安全验证和风险控制出现时任务进入 `waiting_user`。
- 列表页保持在当前标签；岗位详情按顺序在后台临时标签读取并关闭，不再反复跳回首页。详情间和翻页间有随机间隔，默认最多 2 页、12 个岗位；这些措施只能降低异常行为特征，不能保证平台永不触发风控。
- 无有效岗位标题、正文过短、命中排除词或未命中核心方向的页面会在扩展端和后端各过滤一次，不写入岗位库。
- 扩展不会投递、上传简历、发送消息或点击提交按钮。
- 采集结果保存原始 HTML、正文、可见页面截图、来源 URL 和 content hash。

扩展单独说明见 [`browser-extension/README.md`](browser-extension/README.md)。平台页面结构变化时，任务会以 `layout_changed` 暂停，避免在未知页面上盲目点击。

## 用 Codex 或其他 MCP 客户端查本地资料

在 `backend` 目录激活项目虚拟环境，安装可选依赖。

```sh
python -m pip install -e ".[mcp]"
```

数据库尚未创建时，先启动一次 FastAPI 后端完成初始化并导入资料。之后 MCP 客户端通过标准输入输出启动独立进程，直接以只读方式打开本地 SQLite，无需同时运行网页和后端。若使用自定义数据目录，请在客户端为该进程设置相同的 `LOCAL_JOB_AGENT_DATA_DIR` 绝对路径。

仓库的 [.codex/config.toml](.codex/config.toml) 适用于在 macOS 或 Linux 上从仓库根目录打开 Codex、使用 `backend/.venv` 的情况。新开项目会话后使用 `local_job_agent`。其他客户端可将工作目录设为 `backend` 的绝对路径，命令设为虚拟环境内 Python 的绝对路径，参数为 `["-m", "app.mcp_server"]`。Windows 的解释器位于 `backend\.venv\Scripts\python.exe`。

可以直接对客户端说“用 local_job_agent 查看我的上海方向，先找已验证申请表的岗位，再单列需登录的 Agent 开发岗位，附来源和验证时间。”

| 工具 | 用途 |
| --- | --- |
| `list_directions` | 获取求职方向、筛选条件和 ID |
| `recommend_jobs` | 按方向 ID 查询已验证推荐。传 `verified_only=false` 可包含待验证和需登录的岗位，`stale_only=true` 查历史，按返回的 `next_offset` 传 `offset` 翻页 |
| `search_jobs` | 在全部收录中按关键词、城市和公司检索。支持 `status` 过滤和 `offset` 翻页，传 `verified_only=true` 仅看已验证入口 |
| `job_detail` | 按 ID 读取 JD 原文，每次最多 3000 字，可用 `next_offset` 续读 |
| `search_interviews` | 仅检索已导入面经，返回摘录、证据 ID、可信度和来源 |

岗位和面经搜索默认每次 5 条，最多 20 条。工具不联网抓取、不调用模型或向量 API，不提供简历、私人复盘、密钥读取或写入操作。工具返回的内容会进入所选客户端的上下文，客户端仍可能按其服务规则处理数据、消耗额度或收费。网页中原有的 AI 增强和外部向量检索仍受各自的设置控制。

## 可接哪些外部服务

### AI 服务（用户自带 API Key）

项目不提供中转服务器，也不会把 API Key 上传给项目作者。用户在前端“设置 -> AI 服务”中选择厂商并填写自己的 Key，本机后端直接请求对应厂商。

内置预设包括：

- 中国大陆：DeepSeek、阿里云百炼/通义千问、智谱 GLM、Moonshot/Kimi、火山方舟/豆包、百度千帆、腾讯混元、MiniMax、硅基流动。
- 海外：OpenAI、Anthropic Claude、Google Gemini、OpenRouter。
- 本地/自定义：Ollama、LM Studio、自定义 OpenAI 兼容服务。

大多数厂商共用 OpenAI Chat Completions 兼容层；Anthropic 使用单独的 Messages API 适配。模型名称和服务地址都可以在高级设置中修改，因此厂商更新模型时通常不需要修改项目代码。

密钥保存策略：

- 优先保存到操作系统钥匙串（macOS Keychain、Windows Credential Locker 或 Linux Secret Service，由 Python `keyring` 提供）。
- 系统钥匙串不可用时，退回到 `data/.secrets.json`，文件权限限制为仅当前系统用户可读写，并且已加入 `.gitignore`。
- SQLite 只保存厂商、服务地址、模型名和数据授权，不保存 API Key。
- 查询设置的接口只返回“是否配置”和末四位掩码，不返回密钥明文。

不配置 Key 仍可使用岗位采集、本地资料库、关键词检索和规则匹配。配置 Key 并授权简历与岗位资料后，“面试准备”会使用所选模型增强准备重点、风险和行动建议；模型请求失败时自动保留基础规则结果。

隐私边界：API Key 保存在本机，但使用云端模型时，被用户明确授权的内容会直接发送给所选模型厂商。连接测试只发送固定文本“只回复 OK”，不包含求职资料。

### Ollama embedding

1. 安装并启动 Ollama。
2. 拉取 embedding 模型，例如：

```powershell
ollama pull nomic-embed-text
```

3. 在前端设置里配置：

```text
provider: ollama
base_url: http://127.0.0.1:11434
embedding_model: nomic-embed-text
```

4. 在 RAG 设置里选择：

```text
retriever: vector 或 hybrid
vector_store: sqlite
embedding_provider: ollama
embedding_model: nomic-embed-text
```

### LM Studio embedding

1. 在 LM Studio 启动本地 OpenAI-compatible server。
2. 设置 base URL，通常类似：

```text
http://127.0.0.1:1234
```

3. 在 AI 服务的高级设置中选择 LM Studio，并配置 embedding model。

### OpenAI-compatible embedding endpoint

可接任意兼容 `/v1/embeddings` 的服务。

环境变量可选：

```powershell
$env:LOCAL_JOB_AGENT_EMBEDDING_BASE_URL="http://127.0.0.1:1234"
$env:LOCAL_JOB_AGENT_EMBEDDING_API_KEY="your-key-if-needed"
```

隐私注意：

- 默认不允许把 evidence chunks 发到远程服务。
- 如要使用非本地 endpoint，需要在模型隐私设置里显式允许 remote evidence。

### PDF/OCR

PDF 提取：

```powershell
pip install -e ".[pdf]"
```

图片 OCR：

```powershell
pip install -e ".[ocr]"
```

Windows 还需要安装 Tesseract OCR，并确保 `tesseract.exe` 在 `PATH` 中。前端 Connectors 面板会显示 PDF/OCR 依赖是否可用。

### PDF 简历导出

优先使用 WeasyPrint：

```powershell
pip install -e ".[pdf-export]"
```

或者安装本机 `wkhtmltopdf`。如果两者都没有，仍可生成 Markdown、HTML、LaTeX 草稿。

## 本地数据位置

运行时数据默认保存在项目根目录的 `data/` 下：

- `data/app.db`
- `data/artifacts/`
- `data/snapshots/`
- `data/indexes/`
- `data/exports/`

可以通过环境变量切换数据目录：

```powershell
$env:LOCAL_JOB_AGENT_DATA_DIR="E:\my project\job\data-local"
```

## 验证命令

后端语法检查：

```powershell
cd "E:\my project\job"
backend\.venv\Scripts\python.exe -m compileall backend\app backend\tests
```

后端完整测试：

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

前端构建：

```powershell
cd "E:\my project\job\frontend"
npm.cmd run build
```

## 维护原则

- README 需要随着安装步骤、外部服务、数据目录、运行方式变化同步更新。
- 所有 AI 输出必须能追溯到 evidence、source URL 或本地 snapshot。
- 简历优化不能编造经历；需要用户确认的事实必须进入 confirmed facts 后才能使用。
- 采集能力默认低频、限量、用户提供入口，不鼓励绕过平台限制。
