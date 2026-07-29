from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class JobSearchTargetUpsert(BaseModel):
    name: str = Field(min_length=1)
    roles: list[str] = Field(min_length=1)
    cities: list[str] = []
    salary_min_k: int | None = Field(default=None, ge=0)
    salary_max_k: int | None = Field(default=None, ge=0)
    experience: str | None = None
    education: str | None = None
    candidate_type: str | None = None
    job_type: str | None = None
    industries: list[str] = []
    company_sizes: list[str] = []
    work_modes: list[str] = []
    include_keywords: list[str] = []
    exclude_keywords: list[str] = []
    enabled: bool = True


class JobSearchTargetResponse(JobSearchTargetUpsert):
    id: str
    created_at: str
    updated_at: str


class TargetCompanyUpsert(BaseModel):
    name: str = Field(min_length=1)
    aliases: list[str] = []
    official_url: str | None = None
    career_url: str | None = None
    target_keywords: list[str] = []
    enabled: bool = True


class TargetCompanyResponse(TargetCompanyUpsert):
    id: str
    created_at: str
    updated_at: str


class SearchPlanCreateRequest(BaseModel):
    target_id: str
    company_ids: list[str] = []
    include_public_search: bool = True
    search_base_url: str | None = None
    public_sites: list[str] = []
    max_results_per_step: int = Field(default=20, ge=1, le=100)
    max_pages_per_company: int = Field(default=20, ge=1, le=100)
    max_depth: int = Field(default=2, ge=0, le=4)
    rate_limit_seconds: float = Field(default=1.0, ge=0.2, le=30)
    platform_modes: list[Literal["condition_form", "search_url", "current_page"]] = []
    platform_connectors: list[str] = []
    platform_search_urls: dict[str, str] = {}


class SearchPlanStepResponse(BaseModel):
    id: str
    connector_id: str
    mode: str
    label: str
    query: dict
    status: str
    task_id: str | None = None
    requires_user_action: bool = False
    user_action_reason: str | None = None
    result_count: int = 0
    error: str | None = None
    created_at: str
    updated_at: str


class SearchPlanResponse(BaseModel):
    id: str
    target_id: str
    name: str
    status: str
    estimated_pages: int
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    steps: list[SearchPlanStepResponse] = []


class PlatformConnectorCapability(BaseModel):
    connector_id: str
    display_name: str
    modes: list[str]
    requires_local_browser: bool
    guardrails: list[str]
