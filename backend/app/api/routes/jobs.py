from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.jobs.recommendations import list_recommendations
from app.jobs.service import clear_all_jobs, get_job, list_job_versions, list_jobs, parse_evidence_as_job, update_job_review_status
from app.schemas.jobs import JobClearResponse, JobListResponse, JobPostResponse, JobPostVersionListResponse, JobRecommendationListResponse, JobReviewUpdate

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/recommendations", response_model=JobRecommendationListResponse)
def recommendations(target_id: str, review_status: str = "inbox", resume_id: str | None = None, limit: int = Query(default=100, ge=1, le=500)) -> JobRecommendationListResponse:
    try:
        return list_recommendations(target_id, review_status=review_status, limit=limit, resume_id=resume_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Search direction or resume not found") from exc


@router.post("/from-evidence/{evidence_id}", response_model=JobPostResponse)
def parse_job(evidence_id: str) -> JobPostResponse:
    try:
        return parse_evidence_as_job(evidence_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc


@router.get("", response_model=JobListResponse)
def list_job_posts(
    limit: int = Query(default=100, ge=1, le=500),
    q: str | None = None,
    company: str | None = None,
    city: str | None = None,
    skill: str | None = None,
    review_status: str | None = None,
    sort: str = "first_seen_desc",
) -> JobListResponse:
    return JobListResponse(items=list_jobs(limit=limit, query=q, company=company, city=city, skill=skill, review_status=review_status, sort=sort))


@router.delete("", response_model=JobClearResponse)
def clear_jobs() -> JobClearResponse:
    return clear_all_jobs()


@router.patch("/{job_id}/review", response_model=JobPostResponse)
def update_review(job_id: str, payload: JobReviewUpdate) -> JobPostResponse:
    try:
        return update_job_review_status(job_id, payload.review_status, payload.reason, payload.target_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job post not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{job_id}", response_model=JobPostResponse)
def get_job_post(job_id: str) -> JobPostResponse:
    try:
        return get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job post not found") from exc


@router.get("/{job_id}/versions", response_model=JobPostVersionListResponse)
def get_job_versions(job_id: str) -> JobPostVersionListResponse:
    try:
        return JobPostVersionListResponse(items=list_job_versions(job_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job post not found") from exc
