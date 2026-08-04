from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.browser.service import (
    add_task_event,
    authenticate_browser,
    capture_job,
    claim_next_task,
    complete_task,
    create_browser_task,
    create_pairing,
    disconnect_pairing,
    get_pairing_status,
    get_browser_task,
    heartbeat_task,
    list_browser_tasks,
    pause_task,
    resume_task,
)
from app.schemas.browser import (
    BrowserCaptureRequest,
    BrowserCaptureResponse,
    BrowserCompleteRequest,
    BrowserEventRequest,
    BrowserHeartbeatRequest,
    BrowserPairRequest,
    BrowserPairResponse,
    BrowserPairStatusResponse,
    BrowserDisconnectResponse,
    BrowserPauseRequest,
    BrowserTaskCreateRequest,
    BrowserTaskListResponse,
    BrowserTaskResponse,
)


router = APIRouter(prefix="/browser", tags=["browser"])


def pairing_id(x_browser_token: str | None = Header(default=None)) -> str:
    try:
        return authenticate_browser(x_browser_token)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.post("/pairings", response_model=BrowserPairResponse)
def pair(payload: BrowserPairRequest) -> BrowserPairResponse:
    return create_pairing(payload.name, payload.expires_in_days)


@router.get("/pairings/status", response_model=BrowserPairStatusResponse)
def pair_status() -> BrowserPairStatusResponse:
    return get_pairing_status()


@router.delete("/pairings/{pairing_id}", response_model=BrowserDisconnectResponse)
def disconnect(pairing_id: str) -> BrowserDisconnectResponse:
    try:
        return disconnect_pairing(pairing_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Browser pairing not found") from exc


@router.post("/verify", response_model=dict)
def verify(x_browser_token: str | None = Header(default=None)) -> dict:
    return {"ok": True, "pairing_id": pairing_id(x_browser_token)}


@router.get("/tasks", response_model=BrowserTaskListResponse)
def tasks(limit: int = Query(default=100, ge=1, le=500)) -> BrowserTaskListResponse:
    return BrowserTaskListResponse(items=list_browser_tasks(limit))


@router.post("/tasks", response_model=BrowserTaskResponse)
def create_task(payload: BrowserTaskCreateRequest) -> BrowserTaskResponse:
    try:
        return create_browser_task(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/tasks/next", response_model=BrowserTaskResponse | None)
def next_task(x_browser_token: str | None = Header(default=None)) -> BrowserTaskResponse | None:
    return claim_next_task(pairing_id(x_browser_token))


@router.get("/tasks/{task_id}", response_model=BrowserTaskResponse)
def task_detail(task_id: str) -> BrowserTaskResponse:
    try:
        return get_browser_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Browser task not found") from exc


@router.post("/tasks/{task_id}/heartbeat", response_model=BrowserTaskResponse)
def heartbeat(task_id: str, payload: BrowserHeartbeatRequest, x_browser_token: str | None = Header(default=None)) -> BrowserTaskResponse:
    try:
        return heartbeat_task(task_id, pairing_id(x_browser_token), payload.page_number, payload.discovered_count)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/events", response_model=BrowserTaskResponse)
def event(task_id: str, payload: BrowserEventRequest, x_browser_token: str | None = Header(default=None)) -> BrowserTaskResponse:
    try:
        return add_task_event(task_id, pairing_id(x_browser_token), payload)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/pause", response_model=BrowserTaskResponse)
def pause(task_id: str, payload: BrowserPauseRequest, x_browser_token: str | None = Header(default=None)) -> BrowserTaskResponse:
    try:
        return pause_task(task_id, pairing_id(x_browser_token), payload.reason, payload.message, payload.metadata)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/resume", response_model=BrowserTaskResponse)
def resume(task_id: str) -> BrowserTaskResponse:
    try:
        return resume_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Browser task not found") from exc


@router.post("/tasks/{task_id}/captures", response_model=BrowserCaptureResponse)
def capture(task_id: str, payload: BrowserCaptureRequest, x_browser_token: str | None = Header(default=None)) -> BrowserCaptureResponse:
    try:
        return capture_job(task_id, pairing_id(x_browser_token), payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/complete", response_model=BrowserTaskResponse)
def complete(task_id: str, payload: BrowserCompleteRequest, x_browser_token: str | None = Header(default=None)) -> BrowserTaskResponse:
    try:
        return complete_task(task_id, pairing_id(x_browser_token), payload.status, payload.message)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
