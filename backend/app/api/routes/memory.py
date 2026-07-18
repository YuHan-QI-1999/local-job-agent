from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.memory.service import delete_memory_item, list_memory_items, update_memory_item, upsert_memory_item
from app.schemas.memory import MemoryDeleteResponse, MemoryListResponse, MemoryResponse, MemoryUpdateRequest, MemoryUpsertRequest

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("", response_model=MemoryListResponse)
def list_items(memory_type: str | None = None, status: str | None = "active") -> MemoryListResponse:
    return MemoryListResponse(items=list_memory_items(memory_type=memory_type, status=status))


@router.post("", response_model=MemoryResponse)
def create_or_update_item(payload: MemoryUpsertRequest) -> MemoryResponse:
    try:
        return upsert_memory_item(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{memory_id}", response_model=MemoryResponse)
def patch_item(memory_id: str, payload: MemoryUpdateRequest) -> MemoryResponse:
    try:
        return update_memory_item(memory_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Memory item not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{memory_id}", response_model=MemoryDeleteResponse)
def delete_item(memory_id: str) -> MemoryDeleteResponse:
    try:
        return delete_memory_item(memory_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Memory item not found") from exc
