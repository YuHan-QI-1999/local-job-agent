from __future__ import annotations

from pydantic import BaseModel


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
