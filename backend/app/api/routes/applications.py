from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.applications.service import apply_resume_optimization, create_application, create_application_event, generate_application_materials, generate_browser_assist, generate_resume_export, generate_resume_optimization, get_application, list_application_events, list_applications, update_application, update_application_event
from app.schemas.applications import ApplicationBrowserAssistResponse, ApplicationCreateRequest, ApplicationEventCreateRequest, ApplicationEventListResponse, ApplicationEventResponse, ApplicationEventUpdateRequest, ApplicationListResponse, ApplicationResponse, ApplicationUpdateRequest, ResumeExportRequest, ResumeExportResponse, ResumeOptimizationApplyRequest, ResumeOptimizationApplyResponse, ResumeOptimizationResponse

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("", response_model=ApplicationListResponse)
def list_records(limit: int = 100) -> ApplicationListResponse:
    return ApplicationListResponse(items=list_applications(limit=limit))


@router.post("", response_model=ApplicationResponse)
def create_record(payload: ApplicationCreateRequest) -> ApplicationResponse:
    try:
        return create_application(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job post or resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{application_id}", response_model=ApplicationResponse)
def get_record(application_id: str) -> ApplicationResponse:
    try:
        return get_application(application_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application not found") from exc


@router.patch("/{application_id}", response_model=ApplicationResponse)
def update_record(application_id: str, payload: ApplicationUpdateRequest) -> ApplicationResponse:
    try:
        return update_application(application_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application, job post, or resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{application_id}/materials", response_model=ApplicationResponse)
def generate_materials(application_id: str) -> ApplicationResponse:
    try:
        return generate_application_materials(application_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application, job post, or resume not found") from exc


@router.post("/{application_id}/browser-assist", response_model=ApplicationBrowserAssistResponse)
def create_browser_assist(application_id: str) -> ApplicationBrowserAssistResponse:
    try:
        return generate_browser_assist(application_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application, job post, or resume not found") from exc


@router.post("/{application_id}/resume-export", response_model=ResumeExportResponse)
def export_resume(application_id: str, payload: ResumeExportRequest) -> ResumeExportResponse:
    try:
        return generate_resume_export(application_id, payload.format)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application, job post, or resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{application_id}/resume-optimization", response_model=ResumeOptimizationResponse)
def optimize_resume(application_id: str) -> ResumeOptimizationResponse:
    try:
        return generate_resume_optimization(application_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application, job post, or resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/resume-optimizations/{optimization_id}/apply", response_model=ResumeOptimizationApplyResponse)
def apply_optimization(optimization_id: str, payload: ResumeOptimizationApplyRequest) -> ResumeOptimizationApplyResponse:
    try:
        return apply_resume_optimization(optimization_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume optimization report not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{application_id}/events", response_model=ApplicationEventListResponse)
def list_events(application_id: str, include_done: bool = True) -> ApplicationEventListResponse:
    try:
        return ApplicationEventListResponse(items=list_application_events(application_id, include_done=include_done))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application not found") from exc


@router.post("/{application_id}/events", response_model=ApplicationEventResponse)
def create_event(application_id: str, payload: ApplicationEventCreateRequest) -> ApplicationEventResponse:
    try:
        return create_application_event(application_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/events/{event_id}", response_model=ApplicationEventResponse)
def update_event(event_id: str, payload: ApplicationEventUpdateRequest) -> ApplicationEventResponse:
    try:
        return update_application_event(event_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Application event not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
