from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.matching.service import analyze_match
from app.schemas.matching import MatchReportResponse, MatchRequest

router = APIRouter(prefix="/matching", tags=["matching"])


@router.post("/analyze", response_model=MatchReportResponse)
def analyze(payload: MatchRequest) -> MatchReportResponse:
    try:
        return analyze_match(payload.resume_id, payload.job_post_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume or job post not found") from exc

