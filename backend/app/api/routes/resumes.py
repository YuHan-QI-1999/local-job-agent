from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.resumes.service import analyze_resume, delete_resume, get_resume, get_resume_version_diff, import_resume, list_resume_facts, list_resume_versions, list_resumes, upsert_resume_fact
from app.schemas.resumes import ResumeAnalysisResponse, ResumeDeleteResponse, ResumeFactListResponse, ResumeFactResponse, ResumeFactUpsertRequest, ResumeImportRequest, ResumeListResponse, ResumeResponse, ResumeVersionDiffResponse, ResumeVersionListResponse

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.post("", response_model=ResumeResponse)
def create_resume(payload: ResumeImportRequest) -> ResumeResponse:
    return import_resume(payload)


@router.get("", response_model=ResumeListResponse)
def list_resume_items() -> ResumeListResponse:
    return ResumeListResponse(items=list_resumes())


@router.get("/{resume_id}", response_model=ResumeResponse)
def get_resume_item(resume_id: str) -> ResumeResponse:
    try:
        return get_resume(resume_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume not found") from exc


@router.post("/{resume_id}/analyze", response_model=ResumeAnalysisResponse)
def analyze_resume_item(resume_id: str) -> ResumeAnalysisResponse:
    try:
        return analyze_resume(resume_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume not found") from exc


@router.delete("/{resume_id}", response_model=ResumeDeleteResponse)
def delete_resume_item(resume_id: str) -> ResumeDeleteResponse:
    try:
        return delete_resume(resume_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{resume_id}/facts", response_model=ResumeFactListResponse)
def list_facts(resume_id: str, status: str | None = None) -> ResumeFactListResponse:
    try:
        get_resume(resume_id)
        return ResumeFactListResponse(items=list_resume_facts(resume_id, status=status))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume not found") from exc


@router.get("/{resume_id}/versions", response_model=ResumeVersionListResponse)
def list_versions(resume_id: str) -> ResumeVersionListResponse:
    try:
        return ResumeVersionListResponse(items=list_resume_versions(resume_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume not found") from exc


@router.get("/{resume_id}/versions/diff", response_model=ResumeVersionDiffResponse)
def diff_versions(
    resume_id: str,
    from_version_id: str | None = None,
    to_version_id: str | None = None,
) -> ResumeVersionDiffResponse:
    try:
        return get_resume_version_diff(resume_id, from_version_id, to_version_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume or version not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{resume_id}/facts", response_model=ResumeFactResponse)
def upsert_fact(resume_id: str, payload: ResumeFactUpsertRequest) -> ResumeFactResponse:
    try:
        return upsert_resume_fact(resume_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resume not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
