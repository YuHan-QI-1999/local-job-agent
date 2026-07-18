from __future__ import annotations

from fastapi import APIRouter

from app.schemas.model_settings import ModelSettingsResponse, ModelSettingsUpdate
from app.settings.model_settings import ensure_default_model_settings, update_default_model_settings


router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/model", response_model=ModelSettingsResponse)
def get_model_settings() -> ModelSettingsResponse:
    return ModelSettingsResponse(**ensure_default_model_settings())


@router.put("/model", response_model=ModelSettingsResponse)
def put_model_settings(payload: ModelSettingsUpdate) -> ModelSettingsResponse:
    return ModelSettingsResponse(**update_default_model_settings(payload))
