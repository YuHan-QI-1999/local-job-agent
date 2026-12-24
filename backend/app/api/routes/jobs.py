from __future__ import annotations

from fastapi import BackgroundTasks, APIRouter, HTTPException, Query

from app.jobs.verification import confirm_personally, request_check, run_check, report_broken
from app.jobs.recommendations import list_recommendations
from app.jobs.service import clear_all_jobs, get_job, list_job_versions, list_jobs, parse_evidence_as_job, update_job_review_status
from app.schemas.jobs import JobClearResponse, JobListResponse, JobPostResponse, JobPostVersionListResponse, JobRecommendationListResponse, JobReviewUpdate, PersonalConfirmation

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/recommendations", response_model=JobRecommendationListResponse)
def recommendations(
    target_id: str, review_status: str = "inbox", resume_id: str | None = None, include_stale: bool = False,
    limit: int = Query(default=100, ge=1, le=500), verified_only: bool = True,
) -> JobRecommendationListResponse:
    try:
        return list_recommendations(target_id, review_status=review_status, limit=limit, resume_id=resume_id, include_stale=include_stale, verified_only=verified_only)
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
    offset: int = Query(default=0, ge=0),
    application_status: str | None = None,
    target_id: str | None = None,
    q: str | None = None,
    company: str | None = None,
    city: str | None = None,
    skill: str | None = None,
    review_status: str | None = None,
    sort: str = "first_seen_desc",
) -> JobListResponse:
    if target_id and application_status in ("pending", "login_required", "verified", "invalid", "stale"):
        try:
            result = list_recommendations(
                target_id, review_status=review_status or "inbox", limit=offset + limit + 1,
                application_status=application_status, query=q, city=city, company=company, skill=skill,
            )
        except KeyError as exc:
            raise HTTPException(404, "Search direction not found") from exc
        page = result.items[offset:offset + limit]
        return JobListResponse(
            items=[r.job.model_copy(update={"match_reasons": r.reasons}) for r in page],
            has_more=len(result.items) > offset + limit,
        )
    jobs = list_jobs(application_status=application_status, limit=limit + 1, offset=offset, query=q, company=company, city=city,
                     skill=skill, review_status=review_status, sort=sort)
    return JobListResponse(items=jobs[:limit], has_more=len(jobs) > limit)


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


@router.post("/{job_id}/verify-application", response_model=JobPostResponse)
def verify_application(job_id: str, background_tasks: BackgroundTasks, force: bool = False):
    try:
        token = request_check(job_id, force)
        if token:
            background_tasks.add_task(run_check, job_id, token)
        return get_job(job_id)
    except KeyError as exc:
        raise HTTPException(404, "Job post not found") from exc


@router.put("/{job_id}/personal-confirmation", response_model=JobPostResponse)
def job_confirmation(job_id: str, payload: PersonalConfirmation):
    try:
        return confirm_personally(job_id, payload.status)
    except KeyError as exc:
        raise HTTPException(404, "Job post not found") from exc


@router.post("/{job_id}/report-broken", response_model=JobPostResponse)
def flag_link(job_id: str):
    try:
        return report_broken(job_id)
    except KeyError as exc:
        raise HTTPException(404, "Job post not found") from exc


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
