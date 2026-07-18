from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.jobs.service import get_job, list_job_versions, list_jobs, parse_evidence_as_job
from app.schemas.jobs import JobListResponse, JobPostResponse, JobPostVersionListResponse

router = APIRouter(prefix="/jobs", tags=["jobs"])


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
    sort: str = "first_seen_desc",
) -> JobListResponse:
    return JobListResponse(items=list_jobs(limit=limit, query=q, company=company, city=city, skill=skill, sort=sort))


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
