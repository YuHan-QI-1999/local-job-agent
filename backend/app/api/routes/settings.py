from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.llm.client import ModelConnection, ModelConnectionError, test_model_connection
from app.llm.providers import get_provider_preset, list_provider_presets
from app.llm.secrets import delete_api_key, get_api_key
from app.schemas.model_settings import ModelConnectionTestResponse, ModelSettingsResponse, ModelSettingsUpdate, ProviderPresetResponse
from app.settings.model_settings import ensure_default_model_settings, update_default_model_settings


router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/model", response_model=ModelSettingsResponse)
def get_model_settings() -> ModelSettingsResponse:
    return ModelSettingsResponse(**ensure_default_model_settings())


@router.put("/model", response_model=ModelSettingsResponse)
def put_model_settings(payload: ModelSettingsUpdate) -> ModelSettingsResponse:
    return ModelSettingsResponse(**update_default_model_settings(payload))


@router.get("/model/providers", response_model=list[ProviderPresetResponse])
def get_model_providers() -> list[ProviderPresetResponse]:
    return [ProviderPresetResponse(**item) for item in list_provider_presets()]


@router.delete("/model/api-key", response_model=ModelSettingsResponse)
def remove_model_api_key() -> ModelSettingsResponse:
    settings = ensure_default_model_settings()
    delete_api_key(settings["provider"])
    return ModelSettingsResponse(**ensure_default_model_settings())


@router.post("/model/test", response_model=ModelConnectionTestResponse)
def test_saved_model_connection() -> ModelConnectionTestResponse:
    settings = ensure_default_model_settings()
    preset = get_provider_preset(settings["provider"])
    api_key = get_api_key(settings["provider"])
    if preset.requires_api_key and not api_key:
        raise HTTPException(status_code=400, detail="请先保存这个服务商的 API Key")
    try:
        result = test_model_connection(ModelConnection(
            provider=settings["provider"],
            base_url=settings["base_url"],
            model=settings["model"],
            api_key=api_key,
        ))
    except ModelConnectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ModelConnectionTestResponse(**result)
