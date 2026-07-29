from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone

from app.db.session import get_connection
from app.jobs.service import list_jobs
from app.schemas.jobs import (
    JobRecommendationListResponse,
    JobRecommendationResponse,
    RecommendationDuplicateSignal,
    RecommendationFreshness,
)
from app.search_agent.service import get_target


def list_recommendations(target_id: str, review_status: str = "inbox", limit: int = 100) -> JobRecommendationListResponse:
    target = get_target(target_id)
    jobs = list_jobs(limit=500)
    candidates = [job for job in jobs if not review_status or job.review_status == review_status]
    feedback = _feedback_profile(target_id)
    duplicates = _duplicate_groups(jobs)
    items = [
        _score_job(job, target, feedback, duplicates.get(job.id, []))
        for job in candidates
    ]
    items.sort(key=lambda item: (item.rank_score, item.job.first_seen_at or ""), reverse=True)
    return JobRecommendationListResponse(items=items[:limit], learned_feedback_count=feedback["count"])


def _score_job(job, target, feedback: dict, related_ids: list[str]) -> JobRecommendationResponse:
    haystack = _normalize(f"{job.title} {job.description} {' '.join(job.skills)}")
    title = _normalize(job.title)
    score = 0.0
    reasons: list[str] = []
    conflicts: list[str] = []
    effects: list[str] = []

    core_matches = [value for value in target.roles if _normalize(value) in haystack]
    alias_matches = [value for value in target.role_aliases if _normalize(value) in haystack]
    locked_matches = [value for value in target.locked_keywords if _normalize(value) in haystack]
    suggested_matches = [value for value in target.suggested_keywords if _normalize(value) in haystack]
    excluded_matches = [value for value in target.exclude_keywords if _normalize(value) in haystack]

    if core_matches:
        score += 5
        reasons.append(f"命中核心岗位词“{core_matches[0]}”")
    elif alias_matches:
        score += 3
        reasons.append(f"命中你接受的岗位别名“{alias_matches[0]}”")
    else:
        score -= 2
        conflicts.append("岗位名称和描述没有明显命中核心方向")
    if locked_matches:
        score += min(4, len(locked_matches) * 1.5)
        reasons.append(f"包含必须关键词：{'、'.join(locked_matches[:3])}")
    if target.search_mode == "explore" and suggested_matches:
        score += min(2, len(suggested_matches))
        reasons.append(f"命中探索关键词：{'、'.join(suggested_matches[:3])}")
    if excluded_matches:
        score -= 8
        conflicts.append(f"命中排除词：{'、'.join(excluded_matches[:3])}")

    if target.cities and job.city:
        if any(city in job.city or job.city in city for city in target.cities):
            score += 2
            reasons.append(f"工作地点符合“{job.city}”")
        else:
            score -= 5
            conflicts.append(f"地点“{job.city}”不在目标城市中")

    company_key = _normalize(job.company_name_raw or "")
    if company_key and company_key in feedback["blocked_companies"]:
        score -= 7
        effects.append("你曾因“公司不考虑”忽略过该公司的岗位")
        conflicts.append("该公司与你之前的反馈冲突")
    if title and title in feedback["rejected_titles"]:
        score -= 4
        effects.append("你曾把同名岗位标记为“方向不符”")

    freshness = _freshness(job.posted_at or job.first_seen_at)
    if freshness.status == "new":
        score += 1.5
    elif freshness.status == "stale":
        score -= 2
        conflicts.append("岗位已收录较长时间，投递前需要确认是否仍有效")

    if effects or excluded_matches or (conflicts and score < 1):
        level = "conflict"
    elif score >= 7:
        level = "strong"
    elif score >= 3:
        level = "possible"
    else:
        level = "weak"
    duplicate = RecommendationDuplicateSignal(
        possible=bool(related_ids), related_job_ids=related_ids,
        reason="发现同公司、同城市的相似岗位记录" if related_ids else None,
    )
    return JobRecommendationResponse(
        job=job, direction_id=target.id, direction_name=target.name,
        relevance_level=level, reasons=reasons[:4], conflicts=conflicts[:4],
        feedback_effects=effects[:3], freshness=freshness, duplicate=duplicate,
        rank_score=score,
    )


def _feedback_profile(target_id: str) -> dict:
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT jf.reason, jp.title, jp.company_name_raw
               FROM job_feedback jf JOIN job_posts jp ON jp.id=jf.job_post_id
               WHERE jf.feedback_type='ignored' AND (jf.target_id=? OR jf.target_id IS NULL)
               ORDER BY jf.created_at DESC""",
            (target_id,),
        ).fetchall()
    finally:
        conn.close()
    blocked_companies = {
        _normalize(row["company_name_raw"] or "") for row in rows
        if row["reason"] == "公司不考虑" and row["company_name_raw"]
    }
    rejected_titles = {
        _normalize(row["title"] or "") for row in rows
        if row["reason"] == "方向不符" and row["title"]
    }
    return {"count": len(rows), "blocked_companies": blocked_companies, "rejected_titles": rejected_titles}


def _duplicate_groups(jobs: list) -> dict[str, list[str]]:
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for job in jobs:
        company = _normalize(job.company_name_raw or "")
        title = _normalize_title(job.title)
        city = _normalize(job.city or "")
        if company and title:
            groups[(company, title, city)].append(job.id)
    related: dict[str, list[str]] = {}
    for ids in groups.values():
        if len(ids) > 1:
            for job_id in ids:
                related[job_id] = [item for item in ids if item != job_id]
    return related


def _freshness(value: str | None) -> RecommendationFreshness:
    if not value:
        return RecommendationFreshness(status="unknown", label="发布时间未知")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        days = max(0, (datetime.now(timezone.utc) - parsed).days)
    except ValueError:
        return RecommendationFreshness(status="unknown", label="发布时间待确认")
    if days <= 3:
        return RecommendationFreshness(status="new", label="最近 3 天发现", days_old=days)
    if days <= 14:
        return RecommendationFreshness(status="recent", label="最近两周发现", days_old=days)
    if days <= 45:
        return RecommendationFreshness(status="aging", label=f"已收录 {days} 天", days_old=days)
    return RecommendationFreshness(status="stale", label=f"已收录 {days} 天，需确认有效性", days_old=days)


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.lower())


def _normalize_title(value: str) -> str:
    normalized = re.sub(r"(高级|资深|初级|专家|工程师|顾问|校招|社招)", "", value, flags=re.IGNORECASE)
    return _normalize(normalized)
