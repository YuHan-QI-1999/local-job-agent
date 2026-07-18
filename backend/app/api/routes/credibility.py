from __future__ import annotations

from fastapi import APIRouter

from fastapi import HTTPException

from app.credibility.service import ensure_default_profile, update_default_source_type_weights
from app.schemas.credibility import CredibilityProfileResponse, SourceTypeWeightsUpdate

router = APIRouter(prefix="/credibility", tags=["credibility"])


@router.get("/default", response_model=CredibilityProfileResponse)
def get_default_profile() -> CredibilityProfileResponse:
    return CredibilityProfileResponse(**ensure_default_profile())


@router.put("/default/source-type", response_model=CredibilityProfileResponse)
def update_default_source_type(payload: SourceTypeWeightsUpdate) -> CredibilityProfileResponse:
    try:
        return CredibilityProfileResponse(**update_default_source_type_weights(payload.source_type))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
