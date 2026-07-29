from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import applications, automation, browser, connectors, credibility, evidence, interview, jobs, matching, memory, preparation, rag, resumes, search_agent, settings, target_jobs, tasks
from app.automation.service import start_scheduler, stop_scheduler
from app.credibility.service import ensure_default_profile
from app.db.init_db import init_db
from app.rag.settings import ensure_default_rag_settings
from app.settings.model_settings import ensure_default_model_settings


app = FastAPI(title="Local Job Intelligence Agent", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_origin_regex=r"(?:https?://(?:127\.0\.0\.1|localhost):517\d|chrome-extension://[a-p]{32})",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()
    ensure_default_profile()
    ensure_default_model_settings()
    ensure_default_rag_settings()
    start_scheduler()


@app.on_event("shutdown")
def shutdown() -> None:
    stop_scheduler()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


app.include_router(evidence.router, prefix="/api")
app.include_router(connectors.router, prefix="/api")
app.include_router(credibility.router, prefix="/api")
app.include_router(jobs.router, prefix="/api")
app.include_router(resumes.router, prefix="/api")
app.include_router(matching.router, prefix="/api")
app.include_router(rag.router, prefix="/api")
app.include_router(tasks.router, prefix="/api")
app.include_router(interview.router, prefix="/api")
app.include_router(preparation.router, prefix="/api")
app.include_router(settings.router, prefix="/api")
app.include_router(applications.router, prefix="/api")
app.include_router(memory.router, prefix="/api")
app.include_router(search_agent.router, prefix="/api")
app.include_router(browser.router, prefix="/api")
app.include_router(target_jobs.router, prefix="/api")
app.include_router(automation.router, prefix="/api")
