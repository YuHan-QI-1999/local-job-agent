from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class JobReviewUpdate(BaseModel):
    review_status: Literal["inbox", "shortlisted", "ignored"]
    reason: str | None = None
    target_id: str | None = None


class JobPostResponse(BaseModel):
    id: str
    evidence_item_id: str
    title: str
    company_name_raw: str | None = None
    location: str | None = None
    city: str | None = None
    salary_text: str | None = None
    education: str | None = None
    experience: str | None = None
    job_type: str | None = None
    description: str
    duties: list[str]
    requirements: list[str]
    nice_to_have: list[str]
    skills: list[str]
    source_url: str | None = None
    posted_at: str | None = None
    status: str
    review_status: str = "inbox"
    first_seen_at: str | None = None
    last_seen_at: str | None = None


class JobListResponse(BaseModel):
    items: list[JobPostResponse]


class JobClearResponse(BaseModel):
    deleted_jobs: int
    deleted_evidence: int
    cancelled_browser_tasks: int
    cleared_search_runs: int
    removed_files: list[str] = []


class JobPostVersionResponse(BaseModel):
    id: str
    job_post_id: str
    evidence_item_id: str
    content_hash: str
    title: str
    snapshot: dict
    observed_at: str


class JobPostVersionListResponse(BaseModel):
    items: list[JobPostVersionResponse]


class RecommendationFreshness(BaseModel):
    status: Literal["new", "recent", "aging", "stale", "unknown"]
    label: str
    days_old: int | None = None


class RecommendationDuplicateSignal(BaseModel):
    possible: bool = False
    related_job_ids: list[str] = []
    reason: str | None = None


class JobRecommendationResponse(BaseModel):
    job: JobPostResponse
    direction_id: str
    direction_name: str
    relevance_level: Literal["strong", "possible", "weak", "conflict"]
    reasons: list[str] = []
    conflicts: list[str] = []
    feedback_effects: list[str] = []
    freshness: RecommendationFreshness
    duplicate: RecommendationDuplicateSignal
    priority_rank: int = 0
    priority_label: str = "待判断"
    rank_score: float = Field(exclude=True)


class JobRecommendationListResponse(BaseModel):
    items: list[JobRecommendationResponse]
    learned_feedback_count: int = 0
    direction_matched_count: int = 0
    exclusion_counts: dict[str, int] = Field(default_factory=dict)
