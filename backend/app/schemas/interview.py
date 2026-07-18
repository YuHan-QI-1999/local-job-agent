from __future__ import annotations

from pydantic import BaseModel


class InterviewReportResponse(BaseModel):
    id: str
    evidence_item_id: str
    company: str | None = None
    role: str | None = None
    stages: list[str]
    topics: list[str]
    questions: list[str]
    confidence_score: float
    generated_at: str


class InterviewReportListResponse(BaseModel):
    items: list[InterviewReportResponse]

