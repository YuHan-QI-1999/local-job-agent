from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.schemas.matching import MatchReportResponse
from app.schemas.preparation import PreparationReportResponse
from app.schemas.target_jobs import (
    InterviewSearchRunResponse, TargetJobCreateRequest, TargetJobListResponse,
    TargetJobResponse, TargetJobUpdateRequest, TargetJobWorkspaceResponse,
)
from app.target_jobs.service import (
    analyze_target_job, attach_existing_interviews, create_interview_search, create_target_job, get_target_job,
    get_workspace, list_target_jobs, prepare_target_job, update_target_job,
)

router = APIRouter(prefix="/target-jobs", tags=["target-jobs"])


@router.post("", response_model=TargetJobResponse)
def create(payload: TargetJobCreateRequest) -> TargetJobResponse:
    try:
        return create_target_job(payload.job_post_id, payload.resume_id, payload.status, payload.priority, payload.notes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job post or resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("", response_model=TargetJobListResponse)
def list_items() -> TargetJobListResponse:
    return TargetJobListResponse(items=list_target_jobs())


@router.get("/{target_id}", response_model=TargetJobResponse)
def get_item(target_id: str) -> TargetJobResponse:
    try:
        return get_target_job(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc


@router.patch("/{target_id}", response_model=TargetJobResponse)
def update_item(target_id: str, payload: TargetJobUpdateRequest) -> TargetJobResponse:
    try:
        return update_target_job(
            target_id, resume_id=payload.resume_id, status=payload.status, priority=payload.priority,
            notes=payload.notes, supplied_fields=set(payload.model_fields_set),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job or resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{target_id}/workspace", response_model=TargetJobWorkspaceResponse)
def workspace(target_id: str) -> TargetJobWorkspaceResponse:
    try:
        return get_workspace(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc


@router.post("/{target_id}/match", response_model=MatchReportResponse)
def match(target_id: str) -> MatchReportResponse:
    try:
        return analyze_target_job(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{target_id}/preparation", response_model=PreparationReportResponse)
def preparation(target_id: str, interview_scope: str = "strict") -> PreparationReportResponse:
    try:
        return prepare_target_job(target_id, interview_scope)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{target_id}/interview-search", response_model=InterviewSearchRunResponse)
def interview_search(target_id: str) -> InterviewSearchRunResponse:
    try:
        return create_interview_search(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{target_id}/interview-intelligence/refresh", response_model=dict)
def refresh_interview_intelligence(target_id: str) -> dict:
    try:
        return {"attached_count": attach_existing_interviews(target_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc
