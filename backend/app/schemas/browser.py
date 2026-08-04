from __future__ import annotations

from pydantic import BaseModel, Field


class BrowserPairRequest(BaseModel):
    name: str = Field(default="Local browser extension", min_length=1, max_length=120)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class BrowserPairResponse(BaseModel):
    pairing_id: str
    token: str
    expires_at: str | None = None
    server_url: str = "http://127.0.0.1:8000/api"


class BrowserPairStatusResponse(BaseModel):
    state: str
    pairing_id: str | None = None
    name: str | None = None
    created_at: str | None = None
    last_seen_at: str | None = None
    expires_at: str | None = None


class BrowserDisconnectResponse(BaseModel):
    disconnected: bool
    pairing_id: str


class BrowserTaskCreateRequest(BaseModel):
    platform: str
    mode: str
    query: dict = Field(default_factory=dict)
    search_plan_step_id: str | None = None
    max_pages: int = Field(default=3, ge=1, le=20)
    max_jobs: int = Field(default=30, ge=1, le=200)


class BrowserTaskEventResponse(BaseModel):
    id: str
    event_type: str
    message: str | None = None
    metadata: dict = Field(default_factory=dict)
    created_at: str


class BrowserCaptureResponse(BaseModel):
    id: str
    source_url: str
    evidence_item_id: str
    job_post_id: str | None = None
    content_hash: str
    captured_at: str


class BrowserTaskResponse(BaseModel):
    id: str
    search_plan_step_id: str | None = None
    platform: str
    mode: str
    query: dict
    status: str
    claimed_by: str | None = None
    heartbeat_at: str | None = None
    lease_expires_at: str | None = None
    page_number: int
    discovered_count: int
    captured_count: int
    max_pages: int
    max_jobs: int
    requires_user_action: bool
    user_action_reason: str | None = None
    error: str | None = None
    created_at: str
    updated_at: str
    finished_at: str | None = None
    events: list[BrowserTaskEventResponse] = Field(default_factory=list)
    captures: list[BrowserCaptureResponse] = Field(default_factory=list)


class BrowserTaskListResponse(BaseModel):
    items: list[BrowserTaskResponse]


class BrowserHeartbeatRequest(BaseModel):
    page_number: int | None = Field(default=None, ge=0)
    discovered_count: int | None = Field(default=None, ge=0)


class BrowserEventRequest(BaseModel):
    event_type: str = Field(min_length=1)
    message: str | None = None
    metadata: dict = Field(default_factory=dict)


class BrowserPauseRequest(BaseModel):
    reason: str = Field(min_length=1)
    message: str | None = None
    metadata: dict = Field(default_factory=dict)


class BrowserCompleteRequest(BaseModel):
    status: str = "completed"
    message: str | None = None


class BrowserCaptureRequest(BaseModel):
    source_url: str = Field(min_length=1)
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)
    html: str = Field(min_length=1, max_length=5 * 1024 * 1024)
    platform_job_id: str | None = None
    screenshot_data_url: str | None = None
    metadata: dict = Field(default_factory=dict)

