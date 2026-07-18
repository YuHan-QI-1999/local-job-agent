# 本地求职情报 Agent

这是一个开源、本地优先的求职信息工作台，用来批量收集岗位证据、保存原文和快照、分析简历与岗位差距、聚合面经/笔试信息，并生成有来源引用的准备建议和投递材料包。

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

## 可接哪些外部服务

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

3. 在模型设置中选择 LM Studio 或 OpenAI-compatible 形式，并配置 embedding model。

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

当前环境如果没有 pytest，可以直接运行测试函数：

```powershell
backend\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'backend'); import backend.tests.test_mvp_flow as t; ran=[name for name, fn in t.__dict__.items() if name.startswith('test_') and callable(fn) and not fn()]; print(f'direct tests passed: {len(ran)}')"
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
