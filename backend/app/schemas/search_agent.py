from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class JobSearchTargetUpsert(BaseModel):
    name: str = Field(min_length=1)
    preference_text: str | None = None
    company_preferences: list[str] = []
    roles: list[str] = Field(min_length=1)
    cities: list[str] = []
    salary_min_k: int | None = Field(default=None, ge=0)
    salary_max_k: int | None = Field(default=None, ge=0)
    experience: str | None = None
    experiences: list[str] = []
    education: str | None = None
    candidate_type: str | None = None
    candidate_types: list[str] = []
    job_type: str | None = None
    industries: list[str] = []
    company_sizes: list[str] = []
    work_modes: list[str] = []
    include_keywords: list[str] = []
    exclude_keywords: list[str] = []
    role_aliases: list[str] = []
    locked_keywords: list[str] = []
    suggested_keywords: list[str] = []
    search_mode: Literal["strict", "balanced", "explore"] = "balanced"
    enabled: bool = True


class JobSearchTargetResponse(JobSearchTargetUpsert):
    id: str
    created_at: str
    updated_at: str


class SearchTermPreviewResponse(BaseModel):
    target_id: str
    search_mode: Literal["strict", "balanced", "explore"]
    core_roles: list[str]
    accepted_aliases: list[str]
    keywords: list[str]
    exclude_keywords: list[str]
    platform_queries: list[str]
    public_queries: list[str]
    queries: list[str]


class TargetCompanyUpsert(BaseModel):
    target_id: str | None = None
    name: str = Field(min_length=1)
    aliases: list[str] = []
    official_url: str | None = None
    career_url: str | None = None
    target_keywords: list[str] = []
    fit_reason: str | None = None
    fit_score: float = Field(default=0, ge=0, le=100)
    discovery_status: Literal["suggested", "searching", "verified", "unverified", "failed"] = "suggested"
    career_access: Literal["public", "login_required", "mixed", "unknown"] = "unknown"
    career_url_source: Literal["manual", "public_search", "catalog", "unknown"] = "unknown"
    last_error: str | None = None
    enabled: bool = True


class TargetCompanyResponse(TargetCompanyUpsert):
    id: str
    stored_job_count: int = 0
    created_at: str
    updated_at: str


class CareerSiteRegistryItem(BaseModel):
    company_name: str
    career_url: str
    search_url_template: str | None = None
    status: Literal["candidate", "verified", "failing", "rejected"]
    supports_detail: bool
    country_code: str = "CN"
    source_name: str | None = None
    source_url: str | None = None
    success_count: int = 0
    failure_count: int = 0
    last_checked_at: str | None = None
    last_success_at: str | None = None
    last_error: str | None = None
    created_at: str
    updated_at: str


class CompanyDiscoveryRequest(BaseModel):
    target_id: str
    resume_id: str | None = None
    max_companies: int = Field(default=20, ge=1, le=50)
    jobs_per_company: int = Field(default=100, ge=1, le=200)
    search_base_url: str | None = None
    execute_immediately: bool = True


class CompanyDiscoveryResponse(BaseModel):
    target_id: str
    companies: list[TargetCompanyResponse]
    plan_id: str | None = None
    ai_enhanced: bool = False
    analysis_reason: str | None = None


class SearchPlanCreateRequest(BaseModel):
    target_id: str
    company_ids: list[str] = []
    include_public_search: bool = True
    search_base_url: str | None = None
    public_sites: list[str] = []
    max_results_per_step: int = Field(default=20, ge=1, le=100)
    max_pages_per_company: int = Field(default=20, ge=1, le=100)
    max_jobs_per_company: int = Field(default=100, ge=1, le=200)
    max_depth: int = Field(default=2, ge=0, le=4)
    rate_limit_seconds: float = Field(default=1.0, ge=0.2, le=30)
    refresh_existing: bool = True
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


class DirectionSuggestionRequest(BaseModel):
    resume_id: str | None = None
    target_id: str | None = None


class DirectionSuggestion(BaseModel):
    value: str
    kind: Literal["role", "keyword"]
    source: Literal["resume", "market", "existing_target"]
    reason: str
    confidence: float = Field(ge=0, le=1)


class DirectionSuggestionResponse(BaseModel):
    items: list[DirectionSuggestion]


class SearchIntentRequest(BaseModel):
    text: str = Field(min_length=3, max_length=4000)


class SearchIntentResponse(BaseModel):
    summary: str
    roles: list[str] = []
    cities: list[str] = []
    company_sizes: list[str] = []
    experience: str | None = None
    experiences: list[str] = []
    candidate_type: str | None = None
    candidate_types: list[str] = []
    job_type: str | None = None
    industries: list[str] = []
    include_keywords: list[str] = []
    exclude_keywords: list[str] = []
    ai_enhanced: bool = False
    analysis_reason: str | None = None


class DailySearchRunCreateRequest(BaseModel):
    target_id: str
    platform_connectors: list[str] = []
    include_public_search: bool = True
    include_platform_search: bool = True
    search_base_url: str | None = None


class DailySearchRunResponse(BaseModel):
    id: str
    target_id: str
    plan_id: str
    status: str
    summary: str
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


class ActionInboxItem(BaseModel):
    id: str
    kind: str
    title: str
    detail: str
    action_label: str
    action_view: str
    related_id: str | None = None
    priority: int = 0
