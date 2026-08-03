from __future__ import annotations

import json
import re
from pathlib import Path

from app.core.paths import DATA_DIR
from app.db.session import get_connection
from app.evidence.service import import_text_evidence, utc_now
from app.llm.client import ModelConnection, ModelConnectionError, chat_completion
from app.llm.providers import get_provider_preset
from app.llm.secrets import get_api_key
from app.resumes.parser import parse_resume_profile
from app.schemas.evidence import TextImportRequest
from app.schemas.resumes import (
    ResumeDeleteResponse,
    ResumeFactDiffItem,
    ResumeFactResponse,
    ResumeFactUpsertRequest,
    ResumeImportRequest,
    ResumeAnalysisResponse,
    ResumeExperienceGroup,
    ResumeProfileDiffItem,
    ResumeResponse,
    ResumeVersionDiffResponse,
    ResumeVersionResponse,
)
from app.settings.model_settings import ensure_default_model_settings
from app.storage.hash import sha256_text, short_hash


VALID_FACT_STATUSES = {"confirmed", "inferred", "denied"}


def import_resume(payload: ResumeImportRequest) -> ResumeResponse:
    conn = get_connection()
    try:
        existing = conn.execute(
            "SELECT id FROM resumes WHERE name=? AND raw_text=? ORDER BY updated_at DESC LIMIT 1",
            (payload.name, payload.text),
        ).fetchone()
    finally:
        conn.close()
    if existing:
        return get_resume(existing["id"])
    evidence = import_text_evidence(
        TextImportRequest(
            title=f"Resume: {payload.name}",
            text=payload.text,
            source_type="user_upload",
            item_type="resume",
        )
    )
    now = utc_now()
    resume_id = f"res_{short_hash(payload.name + payload.text + now)}"
    profile = parse_resume_profile(payload.text)
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO resumes
            (id, name, artifact_id, raw_text, profile_json, target_direction, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resume_id,
                payload.name,
                evidence.artifact_id,
                payload.text,
                json.dumps(profile, ensure_ascii=False),
                payload.target_direction,
                now,
                now,
            ),
        )
        insert_resume_version(
            conn,
            resume_id=resume_id,
            artifact_id=evidence.artifact_id,
            version_type="imported",
            summary="Initial resume import",
            raw_text=payload.text,
            profile=profile,
            facts=[],
            created_at=now,
        )
        conn.commit()
    finally:
        conn.close()
    for skill in profile.get("skills", []):
        upsert_resume_fact(
            resume_id,
            ResumeFactUpsertRequest(fact_type="skill", value=skill, status="inferred", source="resume_parser"),
        )
    return get_resume(resume_id)


def analyze_resume(resume_id: str) -> ResumeAnalysisResponse:
    resume = get_resume(resume_id)
    baseline = parse_resume_profile(resume.raw_text)
    skills = _dedupe_text(baseline.get("skills", []))
    education = _dedupe_text(baseline.get("education", []))
    experience_groups = _local_experience_groups(resume.raw_text)
    experience_highlights = _experience_group_summaries(experience_groups)
    direction_candidates = _local_direction_candidates(resume.raw_text, skills)
    summary = _local_analysis_summary(skills, education, experience_highlights)
    ai_enhanced = False
    analysis_reason: str | None = None

    settings = ensure_default_model_settings()
    preset = get_provider_preset(settings["provider"])
    api_key = get_api_key(settings["provider"])
    if preset.region != "local" and not settings["allow_remote_resume"]:
        analysis_reason = "remote_resume_permission_not_granted"
    elif preset.requires_api_key and not api_key:
        analysis_reason = "api_key_not_configured"
    else:
        try:
            enhanced = _request_resume_analysis(resume.raw_text, settings, api_key)
            skills = _dedupe_text([*skills, *enhanced.get("skills", [])])[:24]
            education = _dedupe_text([*education, *enhanced.get("education", [])])[:8]
            enhanced_groups = _normalize_experience_groups(enhanced.get("experience_groups", []))
            if enhanced_groups:
                experience_groups = enhanced_groups[:8]
                experience_highlights = _experience_group_summaries(experience_groups)
            elif enhanced.get("experience_highlights"):
                experience_highlights = _dedupe_text(enhanced.get("experience_highlights", []))[:8]
            direction_candidates = _dedupe_text(enhanced.get("direction_candidates", []) or direction_candidates)[:8]
            summary = str(enhanced.get("summary") or summary).strip()[:500]
            ai_enhanced = True
        except (ModelConnectionError, ValueError, json.JSONDecodeError):
            analysis_reason = "model_request_failed"

    profile = {
        **baseline,
        "skills": skills,
        "education": education,
        "experience_highlights": experience_highlights,
        "experience_groups": [group.model_dump() for group in experience_groups],
        "direction_candidates": direction_candidates,
        "analysis_summary": summary,
        "ai_enhanced": ai_enhanced,
        "analysis_reason": analysis_reason,
    }
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE resumes SET profile_json=?, updated_at=? WHERE id=?",
            (json.dumps(profile, ensure_ascii=False), utc_now(), resume_id),
        )
        conn.commit()
    finally:
        conn.close()

    _remove_stale_inferred_experience_facts(resume_id)
    refreshed_facts = list_resume_facts(resume_id)
    existing = {(fact.fact_type.lower(), fact.value.lower()) for fact in refreshed_facts}
    grouped_experience_facts = _experience_group_fact_values(experience_groups) or experience_highlights
    for fact_type, values in (("skill", skills), ("education", education), ("experience", grouped_experience_facts)):
        for value in values:
            if (fact_type, value.lower()) not in existing:
                upsert_resume_fact(
                    resume_id,
                    ResumeFactUpsertRequest(
                        fact_type=fact_type, value=value, status="inferred",
                        source="ai_resume_analysis" if ai_enhanced else "resume_parser",
                        note="请确认这项识别结果是否准确。",
                    ),
                )
    updated = get_resume(resume_id)
    return ResumeAnalysisResponse(
        resume=updated, summary=summary, skills=skills, education=education,
        experience_highlights=experience_highlights, experience_groups=experience_groups,
        direction_candidates=direction_candidates,
        ai_enhanced=ai_enhanced, analysis_reason=analysis_reason,
    )


def _request_resume_analysis(raw_text: str, settings: dict, api_key: str | None) -> dict:
    prompt = (
        "只根据下面的简历原文提取求职画像，不得虚构经历、技能、学历或成绩。"
        "输出严格 JSON 对象，包含 summary（中文短句）、skills（字符串数组）、education（字符串数组）、"
        "experience_groups（数组；同一公司、同一段实习或同一项目必须合并成一个对象；每个对象包含 "
        "title、kind、period、highlights，highlights 只写原文明确的职责和成果）、"
        "direction_candidates（最多 8 个岗位方向）。不要把同一段经历拆成多个对象。\n"
        + raw_text[:16000]
    )
    reply = chat_completion(
        ModelConnection(
            provider=settings["provider"], base_url=settings["base_url"],
            model=settings["model"], api_key=api_key,
        ),
        [
            {"role": "system", "content": "输出严格 JSON，不要使用 Markdown 代码块。"},
            {"role": "user", "content": prompt},
        ],
        max_tokens=1400,
    )
    cleaned = reply.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    payload = json.loads(cleaned)
    if not isinstance(payload, dict):
        raise ValueError("resume analysis must be an object")
    return payload


def _local_experience_highlights(text: str) -> list[str]:
    lines = [re.sub(r"^[\s•·*\-–—]+", "", line).strip() for line in text.splitlines()]
    signals = ("负责", "参与", "开发", "设计", "实现", "优化", "搭建", "主导", "完成", "实习", "工作")
    return _dedupe_text([line for line in lines if 8 <= len(line) <= 100 and any(signal in line for signal in signals)])[:8]


def _local_experience_groups(text: str) -> list[ResumeExperienceGroup]:
    lines = [re.sub(r"^[\s•·*\-–—]+", "", line).strip() for line in text.splitlines()]
    section_kind = "experience"
    in_experience_section = False
    current: dict | None = None
    groups: list[ResumeExperienceGroup] = []
    experience_sections = {"工作经历": "work", "工作经验": "work", "实习经历": "internship", "项目经历": "project", "项目经验": "project", "校园经历": "campus"}
    stop_sections = ("教育背景", "教育经历", "专业技能", "技能清单", "个人技能", "自我评价", "个人信息", "求职意向")
    signals = ("负责", "参与", "开发", "设计", "实现", "优化", "搭建", "主导", "完成", "协助", "实习", "工作")

    def flush() -> None:
        nonlocal current
        if current and current["highlights"]:
            groups.append(ResumeExperienceGroup(**current))
        current = None

    for line in lines:
        if not line:
            continue
        compact = re.sub(r"[：:|｜\s]", "", line)
        matched_section = next(((name, kind) for name, kind in experience_sections.items() if compact == name), None)
        if matched_section:
            flush()
            section_kind = matched_section[1]
            in_experience_section = True
            continue
        if any(compact == item for item in stop_sections):
            flush()
            in_experience_section = False
            continue
        has_entity_marker = any(token in line for token in ("公司", "有限公司", "科技", "工作室", "实验室", "项目", "实习"))
        has_period = bool(re.search(r"(?:19|20)\d{2}[./年-]?(?:\d{1,2})?.{0,12}(?:至今|(?:19|20)\d{2})", line))
        looks_like_header = len(line) <= 80 and (has_entity_marker or has_period) and not any(line.startswith(signal) for signal in signals)
        if looks_like_header:
            flush()
            period_match = re.search(r"((?:19|20)\d{2}[./年-]?(?:\d{1,2})?.{0,12}(?:至今|(?:19|20)\d{2}[./年-]?(?:\d{1,2})?))", line)
            current = {"title": line, "kind": section_kind, "period": period_match.group(1) if period_match else None, "highlights": []}
            in_experience_section = True
            continue
        if in_experience_section and 6 <= len(line) <= 180:
            if current is None:
                current = {"title": {"project": "项目经历", "internship": "实习经历", "campus": "校园经历"}.get(section_kind, "工作经历"), "kind": section_kind, "period": None, "highlights": []}
            current["highlights"].append(line)
        elif not in_experience_section and 8 <= len(line) <= 120 and any(signal in line for signal in signals):
            if current is None:
                current = {"title": "经历概览", "kind": "experience", "period": None, "highlights": []}
            current["highlights"].append(line)
    flush()
    if groups:
        return groups[:8]
    fallback = _local_experience_highlights(text)
    return [ResumeExperienceGroup(title="经历概览", highlights=fallback)] if fallback else []


def _normalize_experience_groups(values) -> list[ResumeExperienceGroup]:
    groups: list[ResumeExperienceGroup] = []
    for item in values or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "经历").strip()
        highlights = _dedupe_text(item.get("highlights", []))[:8]
        if title and highlights:
            groups.append(ResumeExperienceGroup(
                title=title[:120], kind=str(item.get("kind") or "experience")[:30],
                period=str(item.get("period")).strip()[:80] if item.get("period") else None,
                highlights=highlights,
            ))
    return groups


def _experience_group_summaries(groups: list[ResumeExperienceGroup]) -> list[str]:
    return [f"{group.title}：{'；'.join(group.highlights)}" for group in groups]


def _experience_group_fact_values(groups: list[ResumeExperienceGroup]) -> list[str]:
    values: list[str] = []
    for group in groups:
        period = f"（{group.period}）" if group.period and group.period not in group.title else ""
        values.append(f"{group.title}{period}\n" + "\n".join(f"• {item}" for item in group.highlights))
    return values


def _remove_stale_inferred_experience_facts(resume_id: str) -> None:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id FROM resume_facts WHERE resume_id=? AND fact_type='experience' AND status='inferred' AND source IN ('resume_parser', 'ai_resume_analysis')",
            (resume_id,),
        ).fetchall()
        for row in rows:
            conn.execute("DELETE FROM evidence_chunks WHERE id=?", (f"chk_fact_{short_hash(row['id'])}",))
            conn.execute("DELETE FROM resume_facts WHERE id=?", (row["id"],))
        conn.commit()
    finally:
        conn.close()


def _local_direction_candidates(text: str, skills: list[str]) -> list[str]:
    haystack = f"{text} {' '.join(skills)}".lower()
    rules = (
        ("后端开发", ("java", "spring", "python", "fastapi", "django", "go", "redis", "mysql")),
        ("前端开发", ("react", "vue", "typescript", "javascript", "前端")),
        ("大模型应用开发", ("llm", "rag", "agent", "大模型", "langchain")),
        ("数据分析", ("sql", "tableau", "power bi", "数据分析", "excel")),
        ("算法工程师", ("pytorch", "tensorflow", "机器学习", "深度学习", "算法")),
        ("产品经理", ("产品经理", "需求分析", "prd", "用户研究")),
        ("测试开发", ("自动化测试", "pytest", "selenium", "测试开发")),
        ("运维 / DevOps", ("docker", "kubernetes", "k8s", "devops", "运维")),
    )
    scored = [(sum(token in haystack for token in tokens), role) for role, tokens in rules]
    return [role for score, role in sorted(scored, reverse=True) if score > 0][:6]


def _local_analysis_summary(skills: list[str], education: list[str], highlights: list[str]) -> str:
    parts = [f"识别到 {len(skills)} 项技能"]
    if education:
        parts.append(f"学历线索：{'、'.join(education)}")
    if highlights:
        parts.append(f"提取了 {len(highlights)} 条经历线索")
    return "；".join(parts) + "。请逐项确认后再用于匹配和简历优化。"


def _dedupe_text(values) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        text = str(value).strip()
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result


def row_to_resume(row) -> ResumeResponse:
    return ResumeResponse(
        id=row["id"],
        name=row["name"],
        raw_text=row["raw_text"],
        profile=json.loads(row["profile_json"]),
        facts=list_resume_facts(row["id"]),
        target_direction=row["target_direction"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_resumes(limit: int = 100) -> list[ResumeResponse]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM resumes ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [row_to_resume(row) for row in rows]
    finally:
        conn.close()


def get_resume(resume_id: str) -> ResumeResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        return row_to_resume(row)
    finally:
        conn.close()


def delete_resume(resume_id: str) -> ResumeDeleteResponse:
    conn = get_connection()
    paths_to_remove: list[str] = []
    resume_source_paths: list[str] = []
    artifact_id: str | None = None
    try:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        artifact_id = row["artifact_id"]

        if artifact_id:
            artifact_row = conn.execute(
                """
                SELECT ra.raw_text_path AS raw_text_path,
                       ss.snapshot_path AS snapshot_path
                FROM raw_artifacts ra
                LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
                WHERE ra.id = ?
                """,
                (artifact_id,),
            ).fetchone()
            if artifact_row is not None:
                if artifact_row["raw_text_path"]:
                    resume_source_paths.append(artifact_row["raw_text_path"])
                if artifact_row["snapshot_path"] and artifact_row["snapshot_path"] != artifact_row["raw_text_path"]:
                    resume_source_paths.append(artifact_row["snapshot_path"])

        export_rows = conn.execute("SELECT content_path FROM resume_exports WHERE resume_id = ?", (resume_id,)).fetchall()
        paths_to_remove.extend(row["content_path"] for row in export_rows if row["content_path"])
        match_evidence_rows = conn.execute(
            """
            SELECT ei.id AS evidence_item_id,
                   ei.artifact_id AS artifact_id,
                   ra.raw_text_path AS raw_text_path,
                   ss.snapshot_path AS snapshot_path
            FROM match_reports mr
            JOIN evidence_items ei ON ei.id = mr.evidence_item_id
            JOIN raw_artifacts ra ON ra.id = ei.artifact_id
            LEFT JOIN source_snapshots ss ON ss.artifact_id = ra.id
            WHERE mr.resume_id = ? AND mr.evidence_item_id IS NOT NULL
            """,
            (resume_id,),
        ).fetchall()
        match_evidence_ids = [row["evidence_item_id"] for row in match_evidence_rows]
        match_artifact_ids = [row["artifact_id"] for row in match_evidence_rows]
        for match_row in match_evidence_rows:
            if match_row["raw_text_path"]:
                paths_to_remove.append(match_row["raw_text_path"])
            if match_row["snapshot_path"] and match_row["snapshot_path"] != match_row["raw_text_path"]:
                paths_to_remove.append(match_row["snapshot_path"])

        now = utc_now()
        conn.execute("DELETE FROM resume_exports WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM resume_optimization_reports WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM preparation_reports WHERE resume_id = ?", (resume_id,))
        conn.execute("DELETE FROM match_reports WHERE resume_id = ?", (resume_id,))
        for evidence_id in match_evidence_ids:
            conn.execute("DELETE FROM rag_embeddings WHERE chunk_id IN (SELECT id FROM evidence_chunks WHERE evidence_item_id = ?)", (evidence_id,))
            conn.execute("DELETE FROM evidence_chunks WHERE evidence_item_id = ?", (evidence_id,))
            conn.execute("DELETE FROM evidence_items WHERE id = ?", (evidence_id,))
        for match_artifact_id in match_artifact_ids:
            conn.execute("DELETE FROM source_snapshots WHERE artifact_id = ?", (match_artifact_id,))
            conn.execute("DELETE FROM raw_artifacts WHERE id = ?", (match_artifact_id,))
        conn.execute("DELETE FROM resume_facts WHERE resume_id = ?", (resume_id,))
        conn.execute(
            """
            UPDATE applications
            SET resume_id = NULL,
                materials_json = '{}',
                updated_at = ?
            WHERE resume_id = ?
            """,
            (now, resume_id),
        )
        conn.execute("UPDATE target_jobs SET resume_id=NULL, updated_at=? WHERE resume_id=?", (now, resume_id))
        conn.execute("DELETE FROM resumes WHERE id = ?", (resume_id,))
        artifact_still_used = bool(artifact_id and conn.execute("SELECT 1 FROM resumes WHERE artifact_id=? LIMIT 1", (artifact_id,)).fetchone())
        if artifact_id and not artifact_still_used:
            paths_to_remove.extend(resume_source_paths)
            conn.execute(
                """
                DELETE FROM rag_embeddings
                WHERE chunk_id IN (
                  SELECT ec.id
                  FROM evidence_chunks ec
                  JOIN evidence_items ei ON ei.id = ec.evidence_item_id
                  WHERE ei.artifact_id = ?
                )
                """,
                (artifact_id,),
            )
            conn.execute(
                """
                DELETE FROM evidence_chunks
                WHERE evidence_item_id IN (SELECT id FROM evidence_items WHERE artifact_id = ?)
                """,
                (artifact_id,),
            )
            conn.execute("DELETE FROM evidence_items WHERE artifact_id = ?", (artifact_id,))
            conn.execute("DELETE FROM source_snapshots WHERE artifact_id = ?", (artifact_id,))
            conn.execute("DELETE FROM raw_artifacts WHERE id = ?", (artifact_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    removed_files = [_remove_data_file(path) for path in dict.fromkeys(paths_to_remove)]
    return ResumeDeleteResponse(deleted=True, resume_id=resume_id, artifact_id=artifact_id, removed_files=removed_files)


def validate_fact_payload(payload: ResumeFactUpsertRequest) -> ResumeFactUpsertRequest:
    status = payload.status.strip()
    if status not in VALID_FACT_STATUSES:
        raise ValueError("fact status must be confirmed, inferred, or denied")
    return ResumeFactUpsertRequest(
        fact_type=payload.fact_type.strip(),
        value=payload.value.strip(),
        status=status,
        source=payload.source.strip() if payload.source else None,
        note=payload.note.strip() if payload.note else None,
    )


def upsert_resume_fact(resume_id: str, payload: ResumeFactUpsertRequest) -> ResumeFactResponse:
    get_resume_without_facts(resume_id)
    normalized = validate_fact_payload(payload)
    now = utc_now()
    fact_id = f"fact_{short_hash(resume_id + normalized.fact_type.lower() + normalized.value.lower())}"
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO resume_facts
            (id, resume_id, fact_type, value, status, source, note, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              status = excluded.status,
              source = excluded.source,
              note = excluded.note,
              updated_at = excluded.updated_at
            """,
            (
                fact_id,
                resume_id,
                normalized.fact_type,
                normalized.value,
                normalized.status,
                normalized.source,
                normalized.note,
                now,
                now,
            ),
        )
        sync_resume_fact_chunk(conn, resume_id, fact_id, normalized)
        resume_row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        fact_rows = conn.execute("SELECT * FROM resume_facts WHERE resume_id = ? ORDER BY updated_at DESC", (resume_id,)).fetchall()
        insert_resume_version(
            conn,
            resume_id=resume_id,
            artifact_id=resume_row["artifact_id"],
            version_type="fact_upsert",
            summary=f"{normalized.status} {normalized.fact_type}: {normalized.value}",
            raw_text=resume_row["raw_text"],
            profile=json.loads(resume_row["profile_json"]),
            facts=[fact_row_to_dict(row) for row in fact_rows],
            created_at=now,
        )
        conn.commit()
    finally:
        conn.close()
    return get_resume_fact(fact_id)


def sync_resume_fact_chunk(
    conn,
    resume_id: str,
    fact_id: str,
    fact: ResumeFactUpsertRequest,
) -> None:
    row = conn.execute(
        """
        SELECT ei.id AS evidence_item_id
        FROM resumes r
        JOIN evidence_items ei ON ei.artifact_id = r.artifact_id
        WHERE r.id = ?
        ORDER BY ei.created_at ASC
        LIMIT 1
        """,
        (resume_id,),
    ).fetchone()
    if row is None:
        return
    text = render_resume_fact_chunk(fact)
    conn.execute(
        """
        INSERT INTO evidence_chunks
        (id, evidence_item_id, chunk_index, text, embedding_id, metadata_json)
        VALUES (?, ?, ?, ?, NULL, ?)
        ON CONFLICT(id) DO UPDATE SET
          text = excluded.text,
          metadata_json = excluded.metadata_json
        """,
        (
            f"chk_fact_{short_hash(fact_id)}",
            row["evidence_item_id"],
            10_000,
            text,
            json.dumps(
                {
                    "derived_type": "resume_fact",
                    "resume_id": resume_id,
                    "fact_id": fact_id,
                    "status": fact.status,
                    "fact_type": fact.fact_type,
                },
                ensure_ascii=False,
            ),
        ),
    )


def render_resume_fact_chunk(fact: ResumeFactUpsertRequest) -> str:
    parts = [
        "Resume fact",
        f"status: {fact.status}",
        f"type: {fact.fact_type}",
        f"value: {fact.value}",
    ]
    if fact.source:
        parts.append(f"source: {fact.source}")
    if fact.note:
        parts.append(f"note: {fact.note}")
    if fact.status == "denied":
        parts.append("guardrail: do not claim this fact without new user confirmation")
    return "\n".join(parts)


def insert_resume_version(
    conn,
    *,
    resume_id: str,
    artifact_id: str | None,
    version_type: str,
    summary: str,
    raw_text: str,
    profile: dict,
    facts: list[dict],
    created_at: str,
) -> None:
    payload_hash = sha256_text(raw_text + json.dumps(profile, ensure_ascii=False, sort_keys=True) + json.dumps(facts, ensure_ascii=False, sort_keys=True))
    version_id = f"resver_{short_hash(resume_id + version_type + payload_hash)}"
    conn.execute(
        """
        INSERT OR IGNORE INTO resume_versions
        (id, resume_id, artifact_id, version_type, summary, raw_text_hash, profile_json, facts_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            version_id,
            resume_id,
            artifact_id,
            version_type,
            summary,
            sha256_text(raw_text),
            json.dumps(profile, ensure_ascii=False),
            json.dumps(facts, ensure_ascii=False),
            created_at,
        ),
    )


def list_resume_facts(resume_id: str, status: str | None = None) -> list[ResumeFactResponse]:
    conn = get_connection()
    try:
        if status:
            rows = conn.execute(
                "SELECT * FROM resume_facts WHERE resume_id = ? AND status = ? ORDER BY updated_at DESC",
                (resume_id, status),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM resume_facts WHERE resume_id = ? ORDER BY updated_at DESC",
                (resume_id,),
            ).fetchall()
        return [row_to_fact(row) for row in rows]
    finally:
        conn.close()


def get_resume_fact(fact_id: str) -> ResumeFactResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resume_facts WHERE id = ?", (fact_id,)).fetchone()
        if row is None:
            raise KeyError(fact_id)
        return row_to_fact(row)
    finally:
        conn.close()


def list_resume_versions(resume_id: str) -> list[ResumeVersionResponse]:
    get_resume_without_facts(resume_id)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM resume_versions WHERE resume_id = ? ORDER BY created_at DESC",
            (resume_id,),
        ).fetchall()
        return [row_to_resume_version(row) for row in rows]
    finally:
        conn.close()


def get_resume_version_diff(
    resume_id: str,
    from_version_id: str | None = None,
    to_version_id: str | None = None,
) -> ResumeVersionDiffResponse:
    versions = list_resume_versions(resume_id)
    if len(versions) < 2 and (from_version_id is None or to_version_id is None):
        raise ValueError("at least two resume versions are required for a diff")

    version_by_id = {version.id: version for version in versions}
    if from_version_id is None and to_version_id is None:
        to_version = versions[0]
        from_version = versions[1]
    elif from_version_id is not None and to_version_id is not None:
        try:
            from_version = version_by_id[from_version_id]
            to_version = version_by_id[to_version_id]
        except KeyError as exc:
            raise KeyError(str(exc)) from exc
    else:
        raise ValueError("from_version_id and to_version_id must be provided together")

    profile_changes = diff_profiles(from_version.profile, to_version.profile)
    fact_changes = diff_facts(from_version.facts, to_version.facts)
    counts = {"added": 0, "removed": 0, "changed": 0}
    for item in fact_changes:
        counts[item.change_type] = counts.get(item.change_type, 0) + 1

    return ResumeVersionDiffResponse(
        resume_id=resume_id,
        from_version_id=from_version.id,
        to_version_id=to_version.id,
        from_summary=from_version.summary,
        to_summary=to_version.summary,
        profile_changes=profile_changes,
        fact_changes=fact_changes,
        fact_change_counts=counts,
    )


def diff_profiles(before: dict, after: dict) -> list[ResumeProfileDiffItem]:
    changes: list[ResumeProfileDiffItem] = []
    for field in sorted(set(before) | set(after)):
        before_value = before.get(field)
        after_value = after.get(field)
        if before_value != after_value:
            changes.append(ResumeProfileDiffItem(field=field, before=before_value, after=after_value))
    return changes


def diff_facts(before: list[dict], after: list[dict]) -> list[ResumeFactDiffItem]:
    before_map = {fact_diff_key(fact): fact for fact in before}
    after_map = {fact_diff_key(fact): fact for fact in after}
    changes: list[ResumeFactDiffItem] = []
    for key in sorted(set(before_map) | set(after_map)):
        before_fact = before_map.get(key)
        after_fact = after_map.get(key)
        fact = after_fact or before_fact or {}
        if before_fact is None:
            changes.append(
                ResumeFactDiffItem(
                    change_type="added",
                    fact_type=fact.get("fact_type", ""),
                    value=fact.get("value", ""),
                    before=None,
                    after=after_fact,
                )
            )
        elif after_fact is None:
            changes.append(
                ResumeFactDiffItem(
                    change_type="removed",
                    fact_type=fact.get("fact_type", ""),
                    value=fact.get("value", ""),
                    before=before_fact,
                    after=None,
                )
            )
        elif comparable_fact(before_fact) != comparable_fact(after_fact):
            changes.append(
                ResumeFactDiffItem(
                    change_type="changed",
                    fact_type=fact.get("fact_type", ""),
                    value=fact.get("value", ""),
                    before=before_fact,
                    after=after_fact,
                )
            )
    return changes


def fact_diff_key(fact: dict) -> tuple[str, str]:
    return (str(fact.get("fact_type", "")).lower(), str(fact.get("value", "")).lower())


def comparable_fact(fact: dict) -> dict:
    return {
        "status": fact.get("status"),
        "source": fact.get("source"),
        "note": fact.get("note"),
    }


def get_resume_without_facts(resume_id: str) -> ResumeResponse:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()
        if row is None:
            raise KeyError(resume_id)
        return ResumeResponse(
            id=row["id"],
            name=row["name"],
            raw_text=row["raw_text"],
            profile=json.loads(row["profile_json"]),
            facts=[],
            target_direction=row["target_direction"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
    finally:
        conn.close()


def row_to_fact(row) -> ResumeFactResponse:
    return ResumeFactResponse(
        id=row["id"],
        resume_id=row["resume_id"],
        fact_type=row["fact_type"],
        value=row["value"],
        status=row["status"],
        source=row["source"],
        note=row["note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_resume_version(row) -> ResumeVersionResponse:
    return ResumeVersionResponse(
        id=row["id"],
        resume_id=row["resume_id"],
        artifact_id=row["artifact_id"],
        version_type=row["version_type"],
        summary=row["summary"],
        raw_text_hash=row["raw_text_hash"],
        profile=json.loads(row["profile_json"]),
        facts=json.loads(row["facts_json"]),
        created_at=row["created_at"],
    )


def fact_row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "resume_id": row["resume_id"],
        "fact_type": row["fact_type"],
        "value": row["value"],
        "status": row["status"],
        "source": row["source"],
        "note": row["note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _remove_data_file(path: str) -> str:
    data_root = DATA_DIR.resolve()
    resolved = Path(path).resolve()
    if data_root != resolved and data_root not in resolved.parents:
        raise ValueError(f"Refusing to remove outside data directory: {resolved}")
    if resolved.exists() and resolved.is_file():
        resolved.unlink()
    return str(resolved)
