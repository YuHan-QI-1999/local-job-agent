from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.schemas.matching import MatchReportResponse
from app.schemas.preparation import PreparationReportResponse
from app.schemas.target_jobs import (
    InterviewDebriefCreateRequest, InterviewDebriefResponse, InterviewSearchRunResponse,
    PracticeItemCreateRequest, PracticeItemResponse, PracticeItemUpdateRequest,
    TargetJobCreateRequest, TargetJobListResponse, TargetCampaignCreateRequest,
    TargetJobResponse, TargetJobUpdateRequest, TargetJobWorkspaceResponse,
)
from app.target_jobs.service import (
    analyze_target_job, attach_existing_interviews, create_debrief, create_interview_search,
    create_practice_item, create_target_campaign, create_target_job, generate_practice_plan,
    get_target_job, get_workspace, list_debriefs, list_practice_items, list_target_jobs,
    prepare_target_job, update_practice_item, update_target_job,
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


@router.post("/campaigns", response_model=TargetJobWorkspaceResponse)
def create_campaign(payload: TargetCampaignCreateRequest) -> TargetJobWorkspaceResponse:
    try:
        return create_target_campaign(payload.job_post_id, payload.resume_id, payload.collect_interviews)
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


@router.get("/{target_id}/practice", response_model=list[PracticeItemResponse])
def practice_items(target_id: str) -> list[PracticeItemResponse]:
    try:
        return list_practice_items(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc


@router.post("/{target_id}/practice/generate", response_model=list[PracticeItemResponse])
def generate_practice(target_id: str) -> list[PracticeItemResponse]:
    try:
        return generate_practice_plan(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc


@router.post("/{target_id}/practice", response_model=PracticeItemResponse)
def add_practice(target_id: str, payload: PracticeItemCreateRequest) -> PracticeItemResponse:
    try:
        return create_practice_item(target_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc


@router.patch("/{target_id}/practice/{item_id}", response_model=PracticeItemResponse)
def save_practice(target_id: str, item_id: str, payload: PracticeItemUpdateRequest) -> PracticeItemResponse:
    try:
        return update_practice_item(target_id, item_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Practice item not found") from exc


@router.get("/{target_id}/debriefs", response_model=list[InterviewDebriefResponse])
def debriefs(target_id: str) -> list[InterviewDebriefResponse]:
    try:
        return list_debriefs(target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc


@router.post("/{target_id}/debriefs", response_model=InterviewDebriefResponse)
def add_debrief(target_id: str, payload: InterviewDebriefCreateRequest) -> InterviewDebriefResponse:
    try:
        return create_debrief(target_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Target job not found") from exc
