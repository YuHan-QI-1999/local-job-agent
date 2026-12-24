from __future__ import annotations

import html
import json
import shutil
import subprocess
import tempfile

from app.core.paths import EXPORTS_DIR, ensure_data_dirs
from app.db.session import get_connection
from app.evidence.service import utc_now
from app.jobs.service import get_job
from app.matching.service import analyze_match
from app.memory.service import list_memory_items
from app.resumes.service import get_resume
from app.resumes.service import upsert_resume_fact
from app.schemas.applications import (
    ApplicationCreateRequest,
    ApplicationBrowserAssistResponse,
    ApplicationEventCreateRequest,
    ApplicationEventResponse,
    ApplicationEventUpdateRequest,
    ApplicationMaterials,
    ApplicationResponse,
    ApplicationUpdateRequest,
    ResumeOptimizationResponse,
    ResumeOptimizationApplyRequest,
    ResumeOptimizationApplyResponse,
    ResumeExportResponse,
)
from app.schemas.resumes import ResumeFactUpsertRequest
from app.storage.hash import short_hash


VALID_APPLICATION_STATUSES = {
    "draft",
    "ready",
    "applied",
    "written_test",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
}

VALID_EVENT_STATUSES = {"todo", "done", "skipped"}
VALID_EVENT_TYPES = {
    "todo",
    "deadline",
    "open_source",
    "submit",
    "written_test",
    "interview",
    "follow_up",
    "note",
}
RESUME_EXPORT_EXTENSIONS = {"markdown": "md", "html": "html", "latex": "tex", "pdf": "pdf"}


def validate_status(status: str) -> str:
    normalized = status.strip()
    if normalized not in VALID_APPLICATION_STATUSES:
        raise ValueError(f"application status must be one of: {', '.join(sorted(VALID_APPLICATION_STATUSES))}")
    return normalized


def validate_event_status(status: str) -> str:
    normalized = status.strip()
    if normalized not in VALID_EVENT_STATUSES:
        raise ValueError(f"event status must be one of: {', '.join(sorted(VALID_EVENT_STATUSES))}")
    return normalized


def validate_event_type(event_type: str) -> str:
    normalized = event_type.strip()
    if normalized not in VALID_EVENT_TYPES:
        raise ValueError(f"event type must be one of: {', '.join(sorted(VALID_EVENT_TYPES))}")
    return normalized


def create_application(payload: ApplicationCreateRequest) -> ApplicationResponse:
    job = get_job(payload.job_post_id)
    if payload.resume_id:
        get_resume(payload.resume_id)
    status = validate_status(payload.status)
    conn = get_connection()
    try:
        existing = conn.execute(
            "SELECT id FROM applications WHERE job_post_id=? ORDER BY updated_at DESC LIMIT 1",
            (payload.job_post_id,),
        ).fetchone()
    finally:
        conn.close()
    if existing:
        current = get_application(existing["id"])
        updates = ApplicationUpdateRequest(
            resume_id=payload.resume_id or current.resume_id,
            status=current.status,
            notes=payload.notes if payload.notes is not None else current.notes,
        )
        return update_application(current.id, updates)
    now = utc_now()
    app_id = f"app_{short_hash(payload.job_post_id + (payload.resume_id or '') + now)}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO applications
            (id, job_post_id, resume_id, status, source_url, notes, materials_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?)
            """,
            (app_id, payload.job_post_id, payload.resume_id, status, job.source_url, payload.notes, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    application = get_application(app_id)
    seed_default_application_events(application.id, job.source_url)
    sync_target_status(application.job_post_id, application.status)
    return get_application(app_id)


def update_application(application_id: str, payload: ApplicationUpdateRequest) -> ApplicationResponse:
    current = get_application(application_id)
    resume_id = payload.resume_id if payload.resume_id is not None else current.resume_id
    if resume_id:
        get_resume(resume_id)
    status = validate_status(payload.status) if payload.status is not None else current.status
    notes = payload.notes if payload.notes is not None else current.notes
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE applications
            SET resume_id = ?, status = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (resume_id, status, notes, now, application_id),
        )
        conn.commit()
    finally:
        conn.close()
    sync_target_status(current.job_post_id, status)
    return get_application(application_id)


def sync_target_status(job_post_id: str, application_status: str) -> None:
    mapped = {
        "draft": "preparing", "ready": "ready", "applied": "applied",
        "written_test": "interviewing", "interview": "interviewing",
        "offer": "offer", "rejected": "rejected", "withdrawn": "archived",
    }.get(application_status)
    if not mapped:
        return
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE target_jobs SET status=?, updated_at=? WHERE job_post_id=?",
            (mapped, utc_now(), job_post_id),
        )
        conn.commit()
    finally:
        conn.close()


def list_applications(limit: int = 100) -> list[ApplicationResponse]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM applications ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        return [row_to_application(row) for row in rows]
    finally:
        conn.close()


def get_application(application_id: str) -> ApplicationResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (application_id,)).fetchone()
        if row is None:
            raise KeyError(application_id)
        return row_to_application(row)
    finally:
        conn.close()


def seed_default_application_events(application_id: str, source_url: str | None) -> None:
    existing = list_application_events(application_id)
    if existing:
        return
    create_application_event(
        application_id,
        ApplicationEventCreateRequest(
            event_type="open_source",
            title="Open original job link and verify the posting",
            note="This helper only opens or records the source link. Submission remains manual.",
            source_url=source_url,
        ),
    )
    create_application_event(
        application_id,
        ApplicationEventCreateRequest(
            event_type="submit",
            title="Submit application manually after reviewing package",
            note="Review confirmed facts, denied guardrails, and resume draft before submitting.",
            source_url=source_url,
        ),
    )


def create_application_event(application_id: str, payload: ApplicationEventCreateRequest) -> ApplicationEventResponse:
    application = get_application(application_id)
    event_type = validate_event_type(payload.event_type)
    status = validate_event_status(payload.status)
    now = utc_now()
    event_id = f"appevt_{short_hash(application_id + payload.title + now)}"
    source_url = payload.source_url if payload.source_url is not None else application.source_url
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO application_events
            (id, application_id, event_type, status, title, note, due_at, source_url, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                application_id,
                event_type,
                status,
                payload.title.strip(),
                payload.note,
                payload.due_at,
                source_url,
                now,
                now,
            ),
        )
        conn.execute("UPDATE applications SET updated_at = ? WHERE id = ?", (now, application_id))
        conn.commit()
    finally:
        conn.close()
    return get_application_event(event_id)


def update_application_event(event_id: str, payload: ApplicationEventUpdateRequest) -> ApplicationEventResponse:
    current = get_application_event(event_id)
    event_type = validate_event_type(payload.event_type) if payload.event_type is not None else current.event_type
    status = validate_event_status(payload.status) if payload.status is not None else current.status
    title = payload.title.strip() if payload.title is not None else current.title
    if not title:
        raise ValueError("event title cannot be empty")
    note = payload.note if payload.note is not None else current.note
    due_at = payload.due_at if payload.due_at is not None else current.due_at
    source_url = payload.source_url if payload.source_url is not None else current.source_url
    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE application_events
            SET event_type = ?, status = ?, title = ?, note = ?, due_at = ?, source_url = ?, updated_at = ?
            WHERE id = ?
            """,
            (event_type, status, title, note, due_at, source_url, now, event_id),
        )
        conn.execute("UPDATE applications SET updated_at = ? WHERE id = ?", (now, current.application_id))
        conn.commit()
    finally:
        conn.close()
    return get_application_event(event_id)


def list_application_events(application_id: str, include_done: bool = True) -> list[ApplicationEventResponse]:
    get_application(application_id)
    where = "WHERE application_id = ?"
    params: list[object] = [application_id]
    if not include_done:
        where += " AND status != 'done'"
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT * FROM application_events
            {where}
            ORDER BY
              CASE WHEN due_at IS NULL OR due_at = '' THEN 1 ELSE 0 END,
              due_at ASC,
              created_at ASC
            """,
            tuple(params),
        ).fetchall()
        return [row_to_application_event(row) for row in rows]
    finally:
        conn.close()


def get_application_event(event_id: str) -> ApplicationEventResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM application_events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise KeyError(event_id)
        return row_to_application_event(row)
    finally:
        conn.close()


def generate_application_materials(application_id: str) -> ApplicationResponse:
    application = get_application(application_id)
    job = get_job(application.job_post_id)
    resume = get_resume(application.resume_id) if application.resume_id else None
    confirmed_facts = []
    denied_facts = []
    skill_gaps: list[str] = []
    evidence_gaps: list[str] = []
    do_not_claim: list[str] = []
    user_memory = [item.model_dump() for item in list_memory_items(status="active")]

    if resume:
        confirmed_facts = [fact.model_dump() for fact in resume.facts if fact.status == "confirmed"]
        denied_facts = [fact.model_dump() for fact in resume.facts if fact.status == "denied"]
        report = analyze_match(resume.id, job.id)
        skill_gaps = report.skill_gaps
        evidence_gaps = report.evidence_gaps
        denied_skill_values = {fact["value"] for fact in denied_facts if fact["fact_type"] == "skill"}
        do_not_claim = sorted(denied_skill_values & set(job.skills))

    checklist = [
        "Open the original job link and confirm the posting is still active.",
        "Use only confirmed resume facts when writing application materials.",
        "Review skill gaps before submitting; add evidence only if the user confirms it is true.",
        "Keep the source URL and local snapshot attached to this application record.",
    ]
    if do_not_claim:
        checklist.append("Do not claim denied required skills unless the user updates the fact status first.")
    if not resume:
        checklist.append("Attach a resume before generating a complete gap-aware package.")

    materials = ApplicationMaterials(
        job={
            "id": job.id,
            "title": job.title,
            "company": job.company_name_raw,
            "skills": job.skills,
        },
        resume={"id": resume.id, "name": resume.name} if resume else None,
        confirmed_facts=confirmed_facts,
        denied_facts=denied_facts,
        skill_gaps=skill_gaps,
        evidence_gaps=evidence_gaps,
        do_not_claim=do_not_claim,
        user_memory=user_memory,
        checklist=checklist,
        source_url=job.source_url,
        generated_at=utc_now(),
    )
    now = utc_now()
    next_status = "ready" if application.status == "draft" else application.status
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE applications
            SET status = ?, materials_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (next_status, json.dumps(materials.model_dump(), ensure_ascii=False), now, application_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_application(application_id)


def generate_browser_assist(application_id: str) -> ApplicationBrowserAssistResponse:
    application = generate_application_materials(application_id)
    materials = application.materials if isinstance(application.materials, ApplicationMaterials) else None
    job = get_job(application.job_post_id)
    source_url = job.apply_url or job.detail_url or job.source_url or application.source_url
    manual_steps = [
        "Open the original source link in the browser.",
        "Verify the posting is still active and the company/role match this local record.",
        "Copy only user-confirmed facts from the local prefill notes if the form asks for resume or cover-letter text.",
        "Do not copy denied facts or unconfirmed optimization suggestions.",
        "Submit manually only after reviewing every field.",
        "Return to this application record and update status, notes, and next reminders.",
    ]
    guardrails = [
        "No automatic submission.",
        "No captcha bypass.",
        "No account automation.",
        "No unconfirmed or denied resume claims.",
    ]
    confirmed = materials.confirmed_facts if materials else []
    do_not_claim = materials.do_not_claim if materials else []
    memory = materials.user_memory if materials else []
    prefill_lines = [
        f"Target: {job.company_name_raw or 'Target company'} - {job.title}",
        f"Source: {source_url or 'No source URL recorded'}",
        "",
        "Confirmed facts available for manual form filling:",
    ]
    prefill_lines.extend([f"- {fact.get('fact_type')}: {fact.get('value')}" for fact in confirmed] or ["- No confirmed facts recorded."])
    prefill_lines.extend(["", "Do not claim:"])
    prefill_lines.extend([f"- {item}" for item in do_not_claim] or ["- No denied required skills recorded for this job."])
    if memory:
        prefill_lines.extend(["", "Local memory context:"])
        prefill_lines.extend([f"- {item.get('memory_type')}: {item.get('key')} = {item.get('value')}" for item in memory])
    prefill_lines.extend(["", "Manual-only workflow: review the original page and submit yourself."])

    event = ensure_browser_assist_event(application_id, source_url)
    return ApplicationBrowserAssistResponse(
        application_id=application_id,
        source_url=source_url,
        manual_steps=manual_steps,
        prefill_notes="\n".join(prefill_lines),
        safety_guardrails=guardrails,
        event_ids=[event.id],
    )


def ensure_browser_assist_event(application_id: str, source_url: str | None) -> ApplicationEventResponse:
    existing = list_application_events(application_id)
    for event in existing:
        if event.event_type == "note" and event.title == "Browser assist local prefill prepared":
            return event
    return create_application_event(
        application_id,
        ApplicationEventCreateRequest(
            event_type="note",
            title="Browser assist local prefill prepared",
            note="Use the generated local notes only as a manual reference. Submission remains user-controlled.",
            source_url=source_url,
        ),
    )


def generate_resume_export(application_id: str, export_format: str = "markdown") -> ResumeExportResponse:
    export_format = export_format.strip().lower()
    if export_format not in RESUME_EXPORT_EXTENSIONS:
        raise ValueError("Only markdown, html, latex, and pdf export are available in the MVP")
    application = generate_application_materials(application_id)
    if not application.resume_id:
        raise ValueError("Application must have a resume before exporting")

    job = get_job(application.job_post_id)
    resume = get_resume(application.resume_id)
    confirmed_facts = [fact for fact in resume.facts if fact.status == "confirmed"]
    denied_facts = [fact for fact in resume.facts if fact.status == "denied"]
    confirmed_skills = sorted({fact.value for fact in confirmed_facts if fact.fact_type == "skill"})
    denied_skills = sorted({fact.value for fact in denied_facts if fact.fact_type == "skill"})
    relevant_skills = sorted(set(confirmed_skills) & set(job.skills))
    do_not_claim = sorted(set(denied_skills) & set(job.skills))
    missing_confirmed_skills = sorted(set(job.skills) - set(confirmed_skills))

    guardrails = {
        "uses_only_confirmed_facts": True,
        "excluded_inferred_facts": [fact.value for fact in resume.facts if fact.status == "inferred"],
        "denied_facts": [fact.model_dump() for fact in denied_facts],
        "do_not_claim": do_not_claim,
        "source_url": job.source_url,
    }
    render_payload = {
        "resume_name": resume.name,
        "job_title": job.title,
        "company": job.company_name_raw,
        "source_url": job.source_url,
        "confirmed_facts": [fact.model_dump() for fact in confirmed_facts],
        "confirmed_skills": confirmed_skills,
        "relevant_skills": relevant_skills,
        "missing_confirmed_skills": missing_confirmed_skills,
        "do_not_claim": do_not_claim,
    }
    content = render_resume_draft(export_format, render_payload)
    now = utc_now()
    export_id = f"export_{short_hash(application_id + export_format + now)}"
    ensure_data_dirs()
    extension = RESUME_EXPORT_EXTENSIONS[export_format]
    output_path = EXPORTS_DIR / f"{export_id}.{extension}"
    if export_format == "pdf":
        write_pdf_file(content, output_path)
    else:
        output_path.write_text(content, encoding="utf-8")
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO resume_exports
            (id, application_id, resume_id, job_post_id, format, content_path, content_text, guardrails_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                export_id,
                application.id,
                resume.id,
                job.id,
                export_format,
                str(output_path),
                content,
                json.dumps(guardrails, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_resume_export(export_id)


def generate_resume_optimization(application_id: str) -> ResumeOptimizationResponse:
    application = generate_application_materials(application_id)
    if not application.resume_id:
        raise ValueError("Application must have a resume before optimization")
    job = get_job(application.job_post_id)
    resume = get_resume(application.resume_id)
    report = analyze_match(resume.id, job.id)

    confirmed_facts = [fact for fact in resume.facts if fact.status == "confirmed"]
    inferred_facts = [fact for fact in resume.facts if fact.status == "inferred"]
    denied_facts = [fact for fact in resume.facts if fact.status == "denied"]
    confirmed_skills = sorted({fact.value for fact in confirmed_facts if fact.fact_type == "skill"})
    inferred_skills = sorted({fact.value for fact in inferred_facts if fact.fact_type == "skill"})
    denied_skills = sorted({fact.value for fact in denied_facts if fact.fact_type == "skill"})
    job_skills = set(job.skills)

    direct_edits: list[dict] = []
    for skill in sorted(set(confirmed_skills) & job_skills):
        fact = next((item for item in confirmed_facts if item.fact_type == "skill" and item.value == skill), None)
        direct_edits.append(
            {
                "section": "skills",
                "action": "add_or_keep",
                "text": skill,
                "reason": f"Skill '{skill}' is user-confirmed and appears in the target job.",
                "source_fact_id": fact.id if fact else None,
            }
        )
    for fact in confirmed_facts:
        if fact.fact_type != "skill":
            direct_edits.append(
                {
                    "section": fact.fact_type,
                    "action": "add_fact",
                    "text": fact.value,
                    "reason": "User-confirmed fact can be used in a resume draft.",
                    "source_fact_id": fact.id,
                }
            )

    needs_confirmation: list[dict] = []
    for skill in sorted(job_skills - set(confirmed_skills) - set(denied_skills)):
        reason = "Job requires this skill, but it is not confirmed by the user."
        if skill in inferred_skills:
            reason = "Parser inferred this skill from the resume, but the user has not confirmed it."
        needs_confirmation.append(
            {
                "section": "skills",
                "action": "confirm_before_adding",
                "text": skill,
                "reason": reason,
            }
        )
    for gap in report.evidence_gaps:
        needs_confirmation.append(
            {
                "section": "experience",
                "action": "add_project_evidence_if_true",
                "text": gap,
                "reason": "The match report found weak evidence; user confirmation is required before rewriting.",
            }
        )

    forbidden_claims = [
        {
            "section": "skills",
            "action": "do_not_add",
            "text": skill,
            "reason": "User denied this skill and the target job requires it.",
        }
        for skill in sorted(set(denied_skills) & job_skills)
    ]
    guardrails = {
        "no_fabrication": True,
        "direct_edits_require_status": "confirmed",
        "needs_confirmation_sources": ["inferred_facts", "job_required_unconfirmed_skills", "match_evidence_gaps"],
        "denied_facts": [fact.model_dump() for fact in denied_facts],
        "source_url": job.source_url,
    }

    now = utc_now()
    optimization_id = f"opt_{short_hash(application.id + now)}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO resume_optimization_reports
            (id, application_id, resume_id, job_post_id, direct_edits_json, needs_confirmation_json,
             forbidden_claims_json, guardrails_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                optimization_id,
                application.id,
                resume.id,
                job.id,
                json.dumps(direct_edits, ensure_ascii=False),
                json.dumps(needs_confirmation, ensure_ascii=False),
                json.dumps(forbidden_claims, ensure_ascii=False),
                json.dumps(guardrails, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_resume_optimization(optimization_id)


def apply_resume_optimization(optimization_id: str, payload: ResumeOptimizationApplyRequest) -> ResumeOptimizationApplyResponse:
    optimization = get_resume_optimization(optimization_id)
    applied: list[dict] = []
    skipped: list[dict] = []
    for item in payload.items:
        if item.source != "needs_confirmation":
            skipped.append({"source": item.source, "index": item.index, "reason": "only needs_confirmation items can be applied"})
            continue
        if item.index >= len(optimization.needs_confirmation):
            skipped.append({"source": item.source, "index": item.index, "reason": "index out of range"})
            continue
        suggestion = optimization.needs_confirmation[item.index]
        fact_type = fact_type_from_optimization_section(str(suggestion.get("section", "")))
        if fact_type is None:
            skipped.append({"source": item.source, "index": item.index, "reason": "suggestion section is not applicable as a resume fact"})
            continue
        fact = upsert_resume_fact(
            optimization.resume_id,
            ResumeFactUpsertRequest(
                fact_type=fact_type,
                value=str(suggestion.get("text", "")).strip(),
                status=item.status,
                source="user_confirmed_optimization",
                note=item.note or str(suggestion.get("reason", "")),
            ),
        )
        applied.append(fact.model_dump())
    return ResumeOptimizationApplyResponse(
        optimization_id=optimization_id,
        resume_id=optimization.resume_id,
        applied_facts=applied,
        skipped=skipped,
        guardrails={
            "requires_user_confirmation": True,
            "applies_only": "needs_confirmation",
            "forbidden_claims_never_applied": True,
        },
    )


def fact_type_from_optimization_section(section: str) -> str | None:
    normalized = section.strip().lower()
    if normalized in {"skills", "skill"}:
        return "skill"
    if normalized in {"experience", "project", "projects"}:
        return "experience"
    if normalized in {"education"}:
        return "education"
    return None


def render_resume_draft(export_format: str, render_payload: dict) -> str:
    if export_format in {"html", "pdf"}:
        return render_html_resume_draft(**render_payload)
    if export_format == "latex":
        return render_latex_resume_draft(**render_payload)
    return render_markdown_resume_draft(**render_payload)


def write_pdf_file(html_content: str, output_path) -> None:
    try:
        from weasyprint import HTML  # type: ignore

        HTML(string=html_content).write_pdf(str(output_path))
        return
    except ImportError:
        pass

    wkhtmltopdf = shutil.which("wkhtmltopdf")
    if wkhtmltopdf:
        with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as handle:
            handle.write(html_content)
            html_path = handle.name
        try:
            subprocess.run([wkhtmltopdf, html_path, str(output_path)], check=True, capture_output=True)
            return
        finally:
            try:
                import os

                os.unlink(html_path)
            except OSError:
                pass

    raise ValueError("PDF export requires optional local WeasyPrint or wkhtmltopdf. Generate HTML/LaTeX instead or install a local PDF renderer.")


def render_markdown_resume_draft(
    *,
    resume_name: str,
    job_title: str,
    company: str | None,
    source_url: str | None,
    confirmed_facts: list[dict],
    confirmed_skills: list[str],
    relevant_skills: list[str],
    missing_confirmed_skills: list[str],
    do_not_claim: list[str],
) -> str:
    target = f"{company or 'Target company'} - {job_title}"
    lines = [
        f"# Resume draft: {resume_name}",
        "",
        f"Target: {target}",
        f"Source: {source_url or 'No source URL recorded'}",
        "",
        "This draft is generated only from user-confirmed facts. Review before sending.",
        "",
        "## Summary Draft",
    ]
    if relevant_skills:
        lines.append(f"- Candidate for {job_title}, with confirmed experience/skills related to {', '.join(relevant_skills)}.")
    elif confirmed_skills:
        lines.append(f"- Candidate for {job_title}; confirmed skills currently recorded: {', '.join(confirmed_skills)}.")
    else:
        lines.append("- No confirmed skills are recorded yet. Confirm facts before turning this into a submission resume.")

    lines.extend(["", "## Confirmed Skills"])
    lines.extend([f"- {skill}" for skill in confirmed_skills] or ["- No confirmed skills recorded."])

    lines.extend(["", "## Confirmed Facts"])
    for fact in confirmed_facts:
        note = f" ({fact['note']})" if fact.get("note") else ""
        lines.append(f"- {fact['fact_type']}: {fact['value']}{note}")
    if not confirmed_facts:
        lines.append("- No confirmed facts recorded.")

    lines.extend(["", "## Needs User Evidence Before Adding"])
    if missing_confirmed_skills:
        lines.extend([f"- {skill}" for skill in missing_confirmed_skills])
    else:
        lines.append("- No missing job skills after confirmed-fact filtering.")

    lines.extend(["", "## Do Not Claim"])
    if do_not_claim:
        lines.extend([f"- {skill}" for skill in do_not_claim])
    else:
        lines.append("- No denied required skills recorded for this job.")

    lines.extend(
        [
            "",
            "## Review Checklist",
            "- Verify the original job link is still active.",
            "- Add project bullets only when the user confirms the project evidence is true.",
            "- Do not convert inferred facts into resume claims without confirmation.",
            "- Keep this export with the application record for traceability.",
            "",
        ]
    )
    return "\n".join(lines)


def render_latex_resume_draft(
    *,
    resume_name: str,
    job_title: str,
    company: str | None,
    source_url: str | None,
    confirmed_facts: list[dict],
    confirmed_skills: list[str],
    relevant_skills: list[str],
    missing_confirmed_skills: list[str],
    do_not_claim: list[str],
) -> str:
    target = f"{company or 'Target company'} - {job_title}"
    if relevant_skills:
        summary = f"Candidate for {job_title}, with confirmed experience/skills related to {', '.join(relevant_skills)}."
    elif confirmed_skills:
        summary = f"Candidate for {job_title}; confirmed skills currently recorded: {', '.join(confirmed_skills)}."
    else:
        summary = "No confirmed skills are recorded yet. Confirm facts before turning this into a submission resume."

    return "\n".join(
        [
            r"\documentclass[11pt]{article}",
            r"\usepackage[margin=0.75in]{geometry}",
            r"\usepackage[T1]{fontenc}",
            r"\usepackage{hyperref}",
            r"\usepackage{enumitem}",
            r"\setlist[itemize]{leftmargin=*}",
            r"\begin{document}",
            rf"\section*{{Resume draft: {latex_escape(resume_name)}}}",
            rf"\textbf{{Target:}} {latex_escape(target)}\\",
            rf"\textbf{{Source:}} {latex_escape(source_url or 'No source URL recorded')}",
            "",
            r"\medskip",
            r"\noindent\textbf{Guardrail:} Generated only from user-confirmed facts. Review before sending. Do not add inferred or denied facts without user confirmation.",
            "",
            r"\section*{Summary Draft}",
            latex_escape(summary),
            "",
            r"\section*{Confirmed Skills}",
            render_latex_list(confirmed_skills, "No confirmed skills recorded."),
            "",
            r"\section*{Confirmed Facts}",
            render_latex_list(
                [format_confirmed_fact(fact) for fact in confirmed_facts],
                "No confirmed facts recorded.",
            ),
            "",
            r"\section*{Needs User Evidence Before Adding}",
            render_latex_list(missing_confirmed_skills, "No missing job skills after confirmed-fact filtering."),
            "",
            r"\section*{Do Not Claim}",
            render_latex_list(do_not_claim, "No denied required skills recorded for this job."),
            "",
            r"\section*{Review Checklist}",
            render_latex_list(
                [
                    "Verify the original job link is still active.",
                    "Add project bullets only when the user confirms the project evidence is true.",
                    "Do not convert inferred facts into resume claims without confirmation.",
                    "Keep this export with the application record for traceability.",
                ],
                "No checklist items.",
            ),
            r"\end{document}",
            "",
        ]
    )


def render_html_resume_draft(
    *,
    resume_name: str,
    job_title: str,
    company: str | None,
    source_url: str | None,
    confirmed_facts: list[dict],
    confirmed_skills: list[str],
    relevant_skills: list[str],
    missing_confirmed_skills: list[str],
    do_not_claim: list[str],
) -> str:
    target = f"{company or 'Target company'} - {job_title}"
    summary = (
        f"Candidate for {job_title}, with confirmed experience/skills related to {', '.join(relevant_skills)}."
        if relevant_skills
        else (
            f"Candidate for {job_title}; confirmed skills currently recorded: {', '.join(confirmed_skills)}."
            if confirmed_skills
            else "No confirmed skills are recorded yet. Confirm facts before turning this into a submission resume."
        )
    )
    source_link = (
        f'<a href="{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a>'
        if source_url
        else "No source URL recorded"
    )
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="en">',
            "<head>",
            '  <meta charset="utf-8" />',
            f"  <title>{html.escape(resume_name)} - resume draft</title>",
            "  <style>",
            "    body { font-family: Arial, sans-serif; color: #1f2933; margin: 40px; line-height: 1.5; }",
            "    h1 { font-size: 28px; margin-bottom: 4px; }",
            "    h2 { font-size: 18px; margin-top: 28px; border-bottom: 1px solid #d8dee8; padding-bottom: 4px; }",
            "    .muted { color: #697586; }",
            "    .guardrail { background: #fff7ed; border: 1px solid #fed7aa; padding: 12px; }",
            "  </style>",
            "</head>",
            "<body>",
            f"  <h1>Resume draft: {html.escape(resume_name)}</h1>",
            f"  <p class=\"muted\">Target: {html.escape(target)}</p>",
            f"  <p class=\"muted\">Source: {source_link}</p>",
            '  <p class="guardrail">Generated only from user-confirmed facts. Review before sending. Do not add inferred or denied facts without user confirmation.</p>',
            "  <h2>Summary Draft</h2>",
            f"  <p>{html.escape(summary)}</p>",
            "  <h2>Confirmed Skills</h2>",
            render_html_list(confirmed_skills, "No confirmed skills recorded."),
            "  <h2>Confirmed Facts</h2>",
            render_html_list(
                [format_confirmed_fact(fact) for fact in confirmed_facts],
                "No confirmed facts recorded.",
            ),
            "  <h2>Needs User Evidence Before Adding</h2>",
            render_html_list(missing_confirmed_skills, "No missing job skills after confirmed-fact filtering."),
            "  <h2>Do Not Claim</h2>",
            render_html_list(do_not_claim, "No denied required skills recorded for this job."),
            "  <h2>Review Checklist</h2>",
            render_html_list(
                [
                    "Verify the original job link is still active.",
                    "Add project bullets only when the user confirms the project evidence is true.",
                    "Do not convert inferred facts into resume claims without confirmation.",
                    "Keep this export with the application record for traceability.",
                ],
                "No checklist items.",
            ),
            "</body>",
            "</html>",
        ]
    )


def render_html_list(items: list[str], empty_text: str) -> str:
    values = items or [empty_text]
    lines = ["  <ul>"]
    lines.extend(f"    <li>{html.escape(value)}</li>" for value in values)
    lines.append("  </ul>")
    return "\n".join(lines)


def render_latex_list(items: list[str], empty_text: str) -> str:
    values = items or [empty_text]
    lines = [r"\begin{itemize}"]
    lines.extend(rf"  \item {latex_escape(value)}" for value in values)
    lines.append(r"\end{itemize}")
    return "\n".join(lines)


def latex_escape(value: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(char, char) for char in value)


def format_confirmed_fact(fact: dict) -> str:
    note = f" ({fact['note']})" if fact.get("note") else ""
    return f"{fact['fact_type']}: {fact['value']}{note}"


def get_resume_export(export_id: str) -> ResumeExportResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resume_exports WHERE id = ?", (export_id,)).fetchone()
        if row is None:
            raise KeyError(export_id)
        return row_to_resume_export(row)
    finally:
        conn.close()


def get_resume_optimization(optimization_id: str) -> ResumeOptimizationResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resume_optimization_reports WHERE id = ?", (optimization_id,)).fetchone()
        if row is None:
            raise KeyError(optimization_id)
        return row_to_resume_optimization(row)
    finally:
        conn.close()


def row_to_resume_export(row) -> ResumeExportResponse:
    return ResumeExportResponse(
        id=row["id"],
        application_id=row["application_id"],
        resume_id=row["resume_id"],
        job_post_id=row["job_post_id"],
        format=row["format"],
        content_path=row["content_path"],
        content_text=row["content_text"],
        guardrails=json.loads(row["guardrails_json"] or "{}"),
        created_at=row["created_at"],
    )


def row_to_resume_optimization(row) -> ResumeOptimizationResponse:
    return ResumeOptimizationResponse(
        id=row["id"],
        application_id=row["application_id"],
        resume_id=row["resume_id"],
        job_post_id=row["job_post_id"],
        direct_edits=json.loads(row["direct_edits_json"]),
        needs_confirmation=json.loads(row["needs_confirmation_json"]),
        forbidden_claims=json.loads(row["forbidden_claims_json"]),
        guardrails=json.loads(row["guardrails_json"] or "{}"),
        created_at=row["created_at"],
    )


def row_to_application_event(row) -> ApplicationEventResponse:
    return ApplicationEventResponse(
        id=row["id"],
        application_id=row["application_id"],
        event_type=row["event_type"],
        status=row["status"],
        title=row["title"],
        note=row["note"],
        due_at=row["due_at"],
        source_url=row["source_url"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_application(row) -> ApplicationResponse:
    raw_materials = json.loads(row["materials_json"] or "{}")
    materials: ApplicationMaterials | dict
    materials = ApplicationMaterials(**raw_materials) if raw_materials else {}
    return ApplicationResponse(
        id=row["id"],
        job_post_id=row["job_post_id"],
        resume_id=row["resume_id"],
        status=row["status"],
        source_url=row["source_url"],
        notes=row["notes"],
        materials=materials,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
