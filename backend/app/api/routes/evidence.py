from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse

from app.connectors.base import SourceRef
from app.connectors.documents import extract_document_text, fetch_extracted_document
from app.connectors.url import UrlConnector
from app.evidence.service import delete_evidence, get_evidence_item, get_evidence_text, import_fetch_result, import_text_evidence, list_evidence, update_evidence_credibility
from app.evidence.structured_import import import_structured_evidence_file
from app.jobs.service import parse_evidence_as_job
from app.schemas.evidence import EvidenceCredibilityUpdate, EvidenceDeleteResponse, EvidenceItemResponse, EvidenceListResponse, StructuredEvidenceImportResponse, TextImportRequest, UrlImportRequest

router = APIRouter(prefix="/evidence", tags=["evidence"])


@router.post("/text", response_model=EvidenceItemResponse)
def import_text(payload: TextImportRequest) -> EvidenceItemResponse:
    return import_text_evidence(payload)


@router.post("/url", response_model=EvidenceItemResponse)
async def import_url(payload: UrlImportRequest) -> EvidenceItemResponse:
    try:
        result = await UrlConnector().fetch(
            SourceRef(
                title=payload.title or payload.url,
                url=payload.url,
                metadata={"item_type": "job_post" if payload.parse_as_job else payload.item_type},
            )
        )
        evidence = import_fetch_result(result)
        if payload.parse_as_job:
            parse_evidence_as_job(evidence.id)
        return evidence
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/file", response_model=EvidenceItemResponse)
async def import_file(
    file: UploadFile = File(...),
    item_type: str = "user_note",
) -> EvidenceItemResponse:
    filename = file.filename or "uploaded-file"
    raw = await file.read()
    try:
        text, connector_name = extract_document_text(filename, raw)
        result = await fetch_extracted_document(filename, text, connector_name, item_type)
        return import_fetch_result(result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/structured-file", response_model=StructuredEvidenceImportResponse)
async def import_structured_file(
    file: UploadFile = File(...),
    item_type: str = "job_post",
    source_type: str = "user_upload",
    parse_as_job: bool = True,
) -> StructuredEvidenceImportResponse:
    filename = file.filename or "structured-import"
    raw = await file.read()
    try:
        return import_structured_evidence_file(
            filename,
            raw,
            default_item_type=item_type,
            default_source_type=source_type,
            parse_as_job=parse_as_job,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("", response_model=EvidenceListResponse)
def list_items(
    limit: int = Query(default=100, ge=1, le=500),
    item_type: str | None = None,
    source_type: str | None = None,
    q: str | None = None,
    min_credibility: float | None = Query(default=None, ge=0, le=1),
    sort: str = "created_desc",
) -> EvidenceListResponse:
    return EvidenceListResponse(
        items=list_evidence(
            limit=limit,
            item_type=item_type,
            source_type=source_type,
            query=q,
            min_credibility=min_credibility,
            sort=sort,
        )
    )


@router.get("/{evidence_id}", response_model=EvidenceItemResponse)
def get_item(evidence_id: str) -> EvidenceItemResponse:
    try:
        return get_evidence_item(evidence_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc


@router.get("/{evidence_id}/raw", response_class=PlainTextResponse)
def get_raw_text(evidence_id: str) -> str:
    try:
        return get_evidence_text(evidence_id, "raw").text
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{evidence_id}/snapshot", response_class=PlainTextResponse)
def get_snapshot_text(evidence_id: str) -> str:
    try:
        return get_evidence_text(evidence_id, "snapshot").text
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{evidence_id}/credibility", response_model=EvidenceItemResponse)
def patch_credibility(evidence_id: str, payload: EvidenceCredibilityUpdate) -> EvidenceItemResponse:
    try:
        return update_evidence_credibility(evidence_id, payload.credibility_user)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{evidence_id}", response_model=EvidenceDeleteResponse)
def delete_item(evidence_id: str) -> EvidenceDeleteResponse:
    try:
        return delete_evidence(evidence_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence item not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
