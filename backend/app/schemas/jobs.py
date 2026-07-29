from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class JobReviewUpdate(BaseModel):
    review_status: Literal["inbox", "shortlisted", "ignored"]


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
    description: str
    duties: list[str]
    requirements: list[str]
    nice_to_have: list[str]
    skills: list[str]
    source_url: str | None = None
    status: str
    review_status: str = "inbox"
    first_seen_at: str | None = None
    last_seen_at: str | None = None


class JobListResponse(BaseModel):
    items: list[JobPostResponse]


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
