from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.preparation.service import create_preparation_report, get_preparation_report, list_preparation_reports
from app.schemas.preparation import PreparationReportListResponse, PreparationReportResponse, PreparationRequest

router = APIRouter(prefix="/preparation", tags=["preparation"])


@router.post("/generate", response_model=PreparationReportResponse)
def generate(payload: PreparationRequest) -> PreparationReportResponse:
    try:
        return create_preparation_report(payload.resume_id, payload.job_post_id, payload.interview_scope)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume or job post not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("", response_model=PreparationReportListResponse)
def list_reports() -> PreparationReportListResponse:
    return PreparationReportListResponse(items=list_preparation_reports())


@router.get("/{report_id}", response_model=PreparationReportResponse)
def get_report(report_id: str) -> PreparationReportResponse:
    try:
        return get_preparation_report(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Preparation report not found") from exc
