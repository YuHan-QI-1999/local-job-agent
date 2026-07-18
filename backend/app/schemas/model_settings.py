from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


ModelProvider = Literal["ollama", "lmstudio", "openai_compatible"]


class ModelSettingsUpdate(BaseModel):
    provider: ModelProvider = "ollama"
    base_url: str = Field(default="http://127.0.0.1:11434", min_length=1)
    model: str = Field(default="qwen2.5", min_length=1)
    embedding_model: str = Field(default="nomic-embed-text", min_length=1)
    local_only: bool = True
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
        if self.local_only:
            self.allow_remote_resume = False
            self.allow_remote_evidence = False
        return self


class ModelSettingsResponse(ModelSettingsUpdate):
    id: str
    created_at: str
    updated_at: str
