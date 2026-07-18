from __future__ import annotations

import csv
import json
from io import StringIO
from typing import Any

from app.evidence.service import import_text_evidence
from app.interview.service import create_interview_report_from_evidence
from app.jobs.service import parse_evidence_as_job
from app.schemas.evidence import EvidenceItemResponse, StructuredEvidenceImportResponse, TextImportRequest


TEXT_FIELDS = ("text", "body", "body_text", "description", "content", "raw_text", "jd")
TITLE_FIELDS = ("title", "name", "job_title", "position", "role")
URL_FIELDS = ("source_url", "url", "link", "job_url")
SOURCE_TYPE_FIELDS = ("source_type", "platform", "source")
ITEM_TYPE_FIELDS = ("item_type", "type")
TEXT_FRAGMENT_FIELDS = (
    "company",
    "role",
    "job_title",
    "position",
    "city",
    "location",
    "salary",
    "requirements",
    "responsibilities",
    "skills",
    "process",
    "questions",
    "topics",
)


def import_structured_evidence_file(
    filename: str,
    raw: bytes,
    default_item_type: str = "job_post",
    default_source_type: str = "user_upload",
    parse_as_job: bool = True,
) -> StructuredEvidenceImportResponse:
    records = parse_structured_records(filename, raw)
    items: list[EvidenceItemResponse] = []
    errors: list[str] = []
    parsed_job_count = 0
    skipped_count = 0

    for index, record in enumerate(records, start=1):
        try:
            payload = record_to_text_import(
                record,
                index=index,
                default_item_type=default_item_type,
                default_source_type=default_source_type,
            )
            if not payload.text.strip():
                skipped_count += 1
                continue
            evidence = import_text_evidence(payload)
            items.append(evidence)
            if parse_as_job and payload.item_type == "job_post":
                parse_evidence_as_job(evidence.id)
                parsed_job_count += 1
            elif payload.item_type == "interview_exp":
                create_interview_report_from_evidence(evidence.id)
        except Exception as exc:
            errors.append(f"record {index}: {exc}")

    return StructuredEvidenceImportResponse(
        imported_count=len(items),
        parsed_job_count=parsed_job_count,
        skipped_count=skipped_count,
        items=items,
        errors=errors,
    )


def parse_structured_records(filename: str, raw: bytes) -> list[dict[str, Any]]:
    text = raw.decode("utf-8-sig")
    lower_name = filename.lower()
    if lower_name.endswith(".json"):
        return normalize_json_records(json.loads(text))
    if lower_name.endswith(".csv"):
        return [dict(row) for row in csv.DictReader(StringIO(text))]
    raise ValueError("structured import supports .json and .csv files")


def normalize_json_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        records = value
    elif isinstance(value, dict):
        for key in ("items", "records", "jobs", "data"):
            if isinstance(value.get(key), list):
                records = value[key]
                break
        else:
            records = [value]
    else:
        raise ValueError("JSON structured import must contain an object or array")

    normalized = []
    for record in records:
        if isinstance(record, dict):
            normalized.append(record)
        else:
            normalized.append({"text": str(record)})
    return normalized


def record_to_text_import(
    record: dict[str, Any],
    index: int,
    default_item_type: str,
    default_source_type: str,
) -> TextImportRequest:
    title = first_string(record, TITLE_FIELDS) or f"Structured record {index}"
    explicit_text = first_string(record, TEXT_FIELDS)
    text = explicit_text or compose_record_text(record, title=title)
    source_url = first_string(record, URL_FIELDS)
    source_type = normalize_source_type(first_string(record, SOURCE_TYPE_FIELDS) or default_source_type)
    item_type = normalize_item_type(first_string(record, ITEM_TYPE_FIELDS) or default_item_type)
    return TextImportRequest(
        title=title,
        text=text,
        source_url=source_url,
        source_type=source_type,
        item_type=item_type,
    )


def first_string(record: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = record.get(key)
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            rendered = ", ".join(str(item).strip() for item in value if str(item).strip())
        else:
            rendered = str(value).strip()
        if rendered:
            return rendered
    return None


def compose_record_text(record: dict[str, Any], title: str | None = None) -> str:
    lines: list[str] = [title] if title else []
    for key in TEXT_FRAGMENT_FIELDS:
        value = record.get(key)
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            rendered = ", ".join(str(item).strip() for item in value if str(item).strip())
        else:
            rendered = str(value).strip()
        if rendered:
            lines.append(f"{key}: {rendered}")
    if lines:
        return "\n".join(lines)
    return json.dumps(record, ensure_ascii=False, indent=2)


def normalize_source_type(value: str) -> str:
    normalized = value.strip().lower().replace(" ", "_")
    if normalized in {"boss", "lagou", "liepin", "zhaopin", "job_board_url"}:
        return "job_board"
    if normalized in {"interview", "interview_exp", "forum"}:
        return "forum_interview"
    return normalized or "user_upload"


def normalize_item_type(value: str) -> str:
    normalized = value.strip().lower().replace(" ", "_")
    if normalized in {"job", "jd", "position"}:
        return "job_post"
    if normalized in {"interview", "interview_exp", "written_test"}:
        return "interview_exp"
    if normalized in {"note", "article"}:
        return "user_note"
    return normalized or "user_note"
