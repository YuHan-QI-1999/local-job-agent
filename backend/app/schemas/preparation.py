from __future__ import annotations

from pydantic import BaseModel


class PreparationRequest(BaseModel):
    resume_id: str
    job_post_id: str
    interview_scope: str = "strict"


class PreparationCitation(BaseModel):
    evidence_item_id: str
    report_id: str | None = None
    title: str
    source_url: str | None = None
    credibility: float


class PreparationReportResponse(BaseModel):
    id: str
    resume_id: str
    job_post_id: str
    match_report_id: str | None = None
    focus_topics: list[str]
    risk_items: list[str]
    action_items: list[str]
    citations: list[PreparationCitation]
    scope: dict = {}
    confidence_score: float
    generated_at: str


class PreparationReportListResponse(BaseModel):
    items: list[PreparationReportResponse]
