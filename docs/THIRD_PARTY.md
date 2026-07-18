# Third Party Notices

This project may borrow architecture, interfaces, or adapted implementation ideas from open-source reference projects. No third-party job, interview, question, or resume datasets are included.

## Current Status

No third-party source code has been copied into the project yet.

The current codebase uses original implementations unless a file explicitly says otherwise. If future work adapts source code from a reference project, add a file-level `Adapted from ...` note and update this document before merging that code.

## Runtime and Development Dependencies

### Backend

- FastAPI, Uvicorn, Pydantic, python-multipart.
- Optional local extractors: pypdf, Pillow, pytesseract.
- Development/test extras: pytest, httpx.

Dependency versions are declared in `backend/pyproject.toml`. Their upstream license terms apply.

### Frontend

- React, React DOM, TypeScript, Vite, `@vitejs/plugin-react`, and React type packages.

Dependency versions are declared in `frontend/package.json` and locked in `frontend/package-lock.json`. Their upstream license terms apply.

## Reference Projects

### FaceTomato

- Source: https://github.com/Infinityay/FaceTomato
- License: AGPL-3.0
- Usage: Architecture and schema inspiration only. No source code copied.

### mcp-jobs

- Source: https://github.com/mergedao/mcp-jobs
- Usage: MCP tool boundary inspiration for future search/detail tools. No source code copied.

### job-search-agent

- Source: https://github.com/vanch007/job-search-agent
- Usage: Scrape task and Playwright connector structure inspiration. No source code copied.

### JobSpy

- Source: https://github.com/speedyapply/JobSpy
- Usage: Multi-source scraper abstraction and JobPost schema inspiration. No source code copied.

### Resume-Matcher

- Source: https://github.com/srbhr/resume-matcher
- License: Apache-2.0
- Usage: Master resume, resume versioning, and template export inspiration. No source code copied.

### kotaemon

- Source: https://github.com/Cinnamon/kotaemon
- Usage: Citation RAG and source preview inspiration. No source code copied.

### localrag

- Source: https://github.com/SilvioBaratto/localrag
- Usage: Local-first RAG chain inspiration. No source code copied.

### JD Lens

- Source: https://github.com/lffengliang-ship-it/jd-lens
- Usage: Screenshot/OCR and privacy-first import inspiration. No source code copied.

### ai-job-scraper

- Source: local reference copy under `reference/batch-2/ai-job-scraper-main`
- License: MIT, from local `LICENSE`.
- Usage: Scraper/task orchestration inspiration only. No source code copied.

### ats-screener

- Source: local reference copy under `reference/batch-2/ats-screener-main`
- License: MIT, from local `LICENSE`.
- Usage: ATS-style resume scoring and UI inspiration only. No source code copied.

### JobFunnel

- Source: local reference copy under `reference/batch-2/JobFunnel-master`
- License: MIT, from local `LICENSE`.
- Usage: Job collection pipeline and filtering inspiration only. No source code copied.

### LightRAG

- Source: local reference copy under `reference/batch-2/LightRAG-main`
- License: MIT, from local `LICENSE`.
- Usage: Graph/RAG indexing architecture inspiration only. No source code copied.

### newcoder-mcp-server

- Source: local reference copy under `reference/batch-2/newcoder-mcp-server-main`
- License: Not confirmed in the local copy; no `LICENSE` file and no `license` field in `package.json`.
- Usage: Nowcoder-style MCP/search boundary inspiration only. Do not copy code unless license compatibility is confirmed.

### RAGFlow

- Source: local reference copy under `reference/batch-2/ragflow-main`
- License: Apache-2.0, from local `LICENSE`.
- Usage: RAG ingestion, document parsing, and workflow architecture inspiration only. No source code copied.
