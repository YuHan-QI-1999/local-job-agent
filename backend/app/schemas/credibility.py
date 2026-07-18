from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class CredibilityProfileResponse(BaseModel):
    id: str
    name: str
    weights: dict
    is_default: bool
    created_at: str
    updated_at: str


class SourceTypeWeightsUpdate(BaseModel):
    source_type: dict[str, float] = Field(default_factory=dict)

    @field_validator("source_type")
    @classmethod
    def validate_weights(cls, value: dict[str, float]) -> dict[str, float]:
        for key, weight in value.items():
            if not key.strip():
                raise ValueError("source type key cannot be empty")
            if weight < 0 or weight > 1:
                raise ValueError("source type weight must be between 0 and 1")
        return value
