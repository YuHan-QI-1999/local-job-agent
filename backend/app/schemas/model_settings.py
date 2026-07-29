from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from app.llm.providers import PROVIDER_MAP


class ModelSettingsUpdate(BaseModel):
    provider: str = "deepseek"
    base_url: str = Field(default="https://api.deepseek.com", min_length=1)
    model: str = Field(default="deepseek-v4-flash", min_length=1)
    embedding_model: str = Field(default="local-hash-v1", min_length=1)
    api_key: str | None = Field(default=None, max_length=4096)
    local_only: bool = False
    allow_remote_resume: bool = False
    allow_remote_evidence: bool = False

    @field_validator("base_url", "model", "embedding_model")
    @classmethod
    def strip_required_string(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("value cannot be empty")
        return stripped

    @model_validator(mode="after")
    def enforce_local_only(self) -> "ModelSettingsUpdate":
        if self.provider not in PROVIDER_MAP:
            raise ValueError(f"unsupported model provider: {self.provider}")
        if self.api_key is not None:
            self.api_key = self.api_key.strip() or None
        if self.provider in {"ollama", "lmstudio"}:
            self.local_only = True
        if self.local_only:
            self.allow_remote_resume = False
            self.allow_remote_evidence = False
        return self


class ModelSettingsResponse(BaseModel):
    id: str
    provider: str
    base_url: str
    model: str
    embedding_model: str
    local_only: bool
    allow_remote_resume: bool
    allow_remote_evidence: bool
    api_key_configured: bool = False
    api_key_masked: str | None = None
    secret_storage: str = "none"
    created_at: str
    updated_at: str


class ProviderPresetResponse(BaseModel):
    id: str
    name: str
    region: str
    api_format: str
    base_url: str
    default_model: str
    requires_api_key: bool
    description: str
    console_url: str | None = None


class ModelConnectionTestResponse(BaseModel):
    ok: bool
    provider: str
    model: str
    latency_ms: int
    message: str
