from __future__ import annotations

from pydantic import BaseModel


class MatchRequest(BaseModel):
    resume_id: str
    job_post_id: str


class MatchReportResponse(BaseModel):
    id: str
    resume_id: str
    job_post_id: str
    evidence_item_id: str | None = None
    total_score: float
    category_scores: dict
    hard_gaps: list[str]
    skill_gaps: list[str]
    evidence_gaps: list[str]
    interview_risks: list[str]
    matched_evidence: list[str]
    recommendations: list[str]
    created_at: str
