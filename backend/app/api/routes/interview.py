from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.interview.service import create_interview_report_from_evidence, get_interview_report, list_interview_reports
from app.schemas.interview import InterviewReportListResponse, InterviewReportResponse

router = APIRouter(prefix="/interview", tags=["interview"])


@router.post("/from-evidence/{evidence_id}", response_model=InterviewReportResponse)
def create_from_evidence(evidence_id: str) -> InterviewReportResponse:
    try:
        return create_interview_report_from_evidence(evidence_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc


@router.get("", response_model=InterviewReportListResponse)
def list_reports() -> InterviewReportListResponse:
    return InterviewReportListResponse(items=list_interview_reports())


@router.get("/{report_id}", response_model=InterviewReportResponse)
def get_report(report_id: str) -> InterviewReportResponse:
    try:
        return get_interview_report(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Interview report not found") from exc

