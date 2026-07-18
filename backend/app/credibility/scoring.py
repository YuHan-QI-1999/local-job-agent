from __future__ import annotations

from dataclasses import dataclass


SOURCE_TYPE_WEIGHTS = {
    "official_site": 0.95,
    "company_career": 0.9,
    "job_board": 0.72,
    "user_upload": 0.7,
    "forum_interview": 0.55,
    "manual_text": 0.45,
    "social_media": 0.42,
    "ai_inference": 0.1,
}

EVIDENCE_FORM_WEIGHTS = {
    "url_and_snapshot": 1.0,
    "url_only": 0.82,
    "snapshot_only": 0.74,
    "pasted_text": 0.52,
}


@dataclass(frozen=True)
class CredibilityInput:
    source_type: str
    has_url: bool
    has_snapshot: bool
    cross_source_repetitions: int = 0
    user_override: float | None = None


def evidence_form(input_data: CredibilityInput) -> str:
    if input_data.has_url and input_data.has_snapshot:
        return "url_and_snapshot"
    if input_data.has_url:
        return "url_only"
    if input_data.has_snapshot:
        return "snapshot_only"
    return "pasted_text"


def score_credibility(input_data: CredibilityInput) -> float:
    if input_data.user_override is not None:
        return max(0.0, min(1.0, input_data.user_override))
    source_score = SOURCE_TYPE_WEIGHTS.get(input_data.source_type, 0.5)
    form_score = EVIDENCE_FORM_WEIGHTS[evidence_form(input_data)]
    repetition_bonus = min(0.12, max(0, input_data.cross_source_repetitions) * 0.04)
    return round(min(1.0, source_score * 0.72 + form_score * 0.28 + repetition_bonus), 3)
