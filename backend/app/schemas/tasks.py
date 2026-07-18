from __future__ import annotations

from pydantic import BaseModel, Field


class UrlBatchTaskRequest(BaseModel):
    name: str = Field(min_length=1)
    urls: list[str] = Field(min_length=1)
    parse_as_job: bool = True


class CompanyCareerTaskRequest(BaseModel):
    name: str = Field(min_length=1)
    start_urls: list[str] = Field(min_length=1)
    keywords: list[str] = []
    max_pages: int = Field(default=20, ge=1, le=100)
    rate_limit_seconds: float = Field(default=1.0, ge=0, le=30)
    parse_as_job: bool = True


class JobBoardSearchTaskRequest(BaseModel):
    name: str = Field(min_length=1)
    start_urls: list[str] = Field(min_length=1)
    keywords: list[str] = []
    max_results: int = Field(default=20, ge=1, le=100)
    rate_limit_seconds: float = Field(default=1.0, ge=0, le=30)
    parse_as_job: bool = True


class SearchTaskItemResponse(BaseModel):
    id: str
    task_id: str
    source_url: str | None = None
    title: str | None = None
    status: str
    evidence_item_id: str | None = None
    job_post_id: str | None = None
    error: str | None = None
    created_at: str
    updated_at: str


class SearchTaskResponse(BaseModel):
    id: str
    name: str
    query: dict
    connector_ids: list[str]
    status: str
    found_count: int
    imported_count: int
    parsed_job_count: int
    errors: list[str]
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    items: list[SearchTaskItemResponse] = []


class SearchTaskListResponse(BaseModel):
    items: list[SearchTaskResponse]


class TaskRecoveryItemResponse(BaseModel):
    task_id: str
    name: str
    status: str
    connector_ids: list[str]
    unfinished_count: int


class TaskRecoveryResponse(BaseModel):
    scheduled_count: int
    items: list[TaskRecoveryItemResponse]
