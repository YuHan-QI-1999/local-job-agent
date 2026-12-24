from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone

from app.db.session import get_connection
from app.search_agent.industries import AI_ROLES, SECTORS, selected_sectors
from app.jobs.relevance import ai_role_evidence, canonical_role, contains_term, title_matches_role
from app.jobs.service import list_jobs, status_group
from app.schemas.jobs import (
    JobRecommendationListResponse,
    JobRecommendationResponse,
    RecommendationDuplicateSignal,
    RecommendationFreshness,
)
from app.search_agent.service import get_target
from app.resumes.service import get_resume


def list_recommendations(
    target_id: str, review_status: str = "inbox", limit: int = 100,
    resume_id: str | None = None, *, include_stale: bool = False, verified_only: bool = False,
    application_status: str | None = None, query: str | None = None, city: str | None = None,
    company: str | None = None, skill: str | None = None,
) -> JobRecommendationListResponse:
    target = get_target(target_id)
    resume = get_resume(resume_id) if resume_id else None
    resume_skills = [str(value).strip() for value in (resume.profile.get("skills", []) if resume else []) if str(value).strip()]
    jobs = list_jobs(limit=None, query=query, city=city,
                     company=company, skill=skill)
    feedback = _feedback_profile(target_id)
    candidates = []
    direction_matched_count = 0
    exclusion_counts: defaultdict[str, int] = defaultdict(int)
    for job in jobs:
        if (review_status and job.review_status != review_status) or _is_low_quality_job(job):
            continue
        match = _direction_match(job, target)
        if not match:
            continue
        direction_matched_count += 1
        conflict = _hard_eligibility_conflict(job, target, feedback)
        if conflict:
            exclusion_counts[conflict] += 1
            continue
        candidates.append((job, match))

    # Each qualified vacancy has exactly one group. Filter and paginate only after counting.
    counts = dict.fromkeys(("verified", "login_required", "pending", "invalid", "stale"), 0)
    duplicates = _duplicate_groups(jobs)
    items, stale = [], []
    for job, match in candidates:
        status = job.application_status
        group = status_group(status)
        item = _score_job(job, target, match, duplicates.get(job.id, []), resume_skills)
        if group != "invalid" and item.freshness.status == "stale":
            group = "stale"
        counts[group] += 1
        if group == "stale":
            exclusion_counts["stale"] += 1
            if include_stale:
                stale.append(item)
            if application_status != "stale":
                continue
        elif group == "invalid" or (verified_only and status != "verified"):
            exclusion_counts[status] += 1
            if application_status is None:
                continue
        if application_status is None or application_status == group:
            items.append(item)

    current = counts["verified"] + counts["pending"] + counts["login_required"]
    empty_reason = None
    if not items:
        if not jobs:
            empty_reason = "filtered_out" if any((company, query, skill, city)) else "empty_library"
        elif not candidates:
            empty_reason = "no_match"
        elif not current:
            empty_reason = "no_current"
        elif application_status is not None:
            empty_reason = "empty_group"
        else:
            empty_reason = "no_verified"

    def ranked(entries):
        entries.sort(key=lambda item: (
            item.relevance_level != "weak", item.rank_score, item.job.last_seen_at or "",
        ), reverse=True)
        return [item.model_copy(update={
            "priority_rank": index,
            "priority_label": "待核实" if item.freshness.status == "stale" else (
                "补充判断" if item.relevance_level == "weak" else _priority_label(item.rank_score)
            ),
        }) for index, item in enumerate(entries[:limit], 1)]

    return JobRecommendationListResponse(
        items=ranked(items), stale_items=ranked(stale), learned_feedback_count=feedback["count"],
        direction_matched_count=direction_matched_count, exclusion_counts=dict(exclusion_counts),
        qualified_count=len(candidates), current_count=current, status_counts=counts, empty_reason=empty_reason,
    )


def _direction_match(job, target) -> tuple[int, str] | None:
    sectors = selected_sectors(target)
    if sectors and not any(job.company_name_raw in SECTORS[s] or s in job.description for s in sectors):
        return None
    if target.search_mode != "strict" and target.roles and set(target.roles) <= set(AI_ROLES):
        return ai_role_evidence(job.title, job.description, target.roles)
    roles = [(role, "核心岗位词", 7) for role in target.roles]
    if target.search_mode != "strict":
        roles.extend((role, "岗位别名", 4) for role in target.role_aliases)
    for role, label, weight in roles:
        if title_matches_role(job.title, role):
            return weight, f"标题命中{label}“{role}”"
    if target.search_mode == "strict":
        return None

    # Preserve composite searches like Python 后端 when the language is in the JD.
    for role, label, weight in roles:
        parts = role.split()
        if len(parts) < 2 or parts[-1].lower() in {"工程师", "开发", "engineer", "developer"}:
            continue
        if title_matches_role(job.title, parts[-1]) and all(
            contains_term(f"{job.title} {job.description}", part) for part in parts[:-1]
        ):
            return weight - 1, f"标题和详情共同命中{label}“{role}”"
    if target.search_mode == "explore":
        for role, label, _ in roles:
            if contains_term(canonical_role(job.description), canonical_role(role)):
                return 1, f"仅详情命中{label}“{role}”，请核对职责"
        for term in target.suggested_keywords:
            if title_matches_role(job.title, term):
                return 1, f"标题命中探索关键词“{term}”"
    return None


def _score_job(job, target, match: tuple[int, str], related_ids: list[str], resume_skills: list[str]) -> JobRecommendationResponse:
    # Hard eligibility has already been checked. Only award positive signals here.
    score, reason = match
    reasons = [reason]
    haystack = f"{job.title} {job.description}"
    preferred_matches = [value for value in target.include_keywords if contains_term(haystack, value)]
    resume_matches = [value for value in resume_skills if contains_term(haystack, value)]
    locked_matches = [value for value in target.locked_keywords if value.strip()]
    suggested_matches = [value for value in target.suggested_keywords if contains_term(haystack, value)]
    if locked_matches:
        score += min(4, len(locked_matches) * 1.5)
        reasons.append(f"包含必须关键词：{'、'.join(locked_matches[:3])}")
    if target.search_mode == "explore" and suggested_matches:
        score += min(2, len(suggested_matches))
        reasons.append(f"命中探索关键词：{'、'.join(suggested_matches[:3])}")
    if preferred_matches:
        score += min(3, len(preferred_matches) * 0.75)
        reasons.append(f"命中优先条件：{'、'.join(preferred_matches[:3])}")
    if resume_matches:
        score += min(4, len(resume_matches) * 0.8)
        reasons.append(f"简历技能匹配：{'、'.join(resume_matches[:4])}")
    if target.cities and job.city:
        score += 2
        reasons.append(f"工作地点符合“{job.city}”")
    if _salary_range_k(job.salary_text) and (target.salary_min_k is not None or target.salary_max_k is not None):
        score += 1
        reasons.append(f"薪资“{job.salary_text}”与目标范围重合")
    if target.education and job.education and None not in (_education_level(target.education), _education_level(job.education)):
        score += 1
        reasons.append(f"学历要求“{job.education}”符合设置")
    if _wanted_experience(target) and _experience_range(job.experience):
        score += 1
        reasons.append(f"经验要求“{job.experience}”符合其中一个经验选项")

    freshness = _freshness(job.posted_at or job.last_seen_at or job.first_seen_at)
    if freshness.status == "new":
        score += 1.5
    level = "weak" if match[0] == 1 else ("strong" if match[0] >= 4 and score >= 7 else "possible")
    duplicate = RecommendationDuplicateSignal(
        possible=bool(related_ids), related_job_ids=related_ids,
        reason="发现同公司、同城市的相似岗位记录" if related_ids else None,
    )
    return JobRecommendationResponse(
        job=job, direction_id=target.id, direction_name=target.name,
        relevance_level=level, reasons=reasons[:6],
        freshness=freshness, duplicate=duplicate,
        rank_score=score,
    )


def _wanted_experience(target):
    values = target.experiences or [target.experience]
    return [item for value in values if (item := _experience_range(value))]


def _hard_eligibility_conflict(job, target, feedback: dict) -> str | None:
    """Reject known hard conflicts before relevance scoring.

    Unknown optional fields can still be ranked for normal social recruitment,
    but student-only directions require explicit campus/internship evidence.
    Collected jobs are not deleted; they simply stay out of recommendations.
    """
    haystack = f"{job.title} {job.description}"
    if any(contains_term(haystack, value) for value in target.exclude_keywords):
        return "excluded_keyword"
    if any(not contains_term(haystack, value) for value in target.locked_keywords if value.strip()):
        return "missing_required_keyword"

    company_key = _normalize(job.company_name_raw or "")
    if company_key and company_key in feedback["blocked_companies"]:
        return "blocked_company"
    if _normalize(job.title) in feedback["rejected_titles"]:
        return "rejected_title"

    if target.cities:
        if not job.city:
            return "city_unknown"
        if not any(_city_matches(job.city, city) for city in target.cities):
            return "city_mismatch"

    wanted_candidate_types = _normalized_candidate_types(target.candidate_types or [target.candidate_type or target.job_type or ""])
    actual_candidate_type = _infer_candidate_type(job)
    if wanted_candidate_types:
        if actual_candidate_type == "conflict":
            return "candidate_type_mismatch"
        student_only = wanted_candidate_types <= {"campus", "internship"}
        if student_only and actual_candidate_type not in wanted_candidate_types:
            return "candidate_type_unverified" if actual_candidate_type == "unknown" else "candidate_type_mismatch"
        if actual_candidate_type != "unknown" and actual_candidate_type not in wanted_candidate_types:
            return "candidate_type_mismatch"

    salary_range = _salary_range_k(job.salary_text)
    if salary_range and (target.salary_min_k is not None or target.salary_max_k is not None):
        wanted_min = target.salary_min_k if target.salary_min_k is not None else 0
        wanted_max = target.salary_max_k if target.salary_max_k is not None else float("inf")
        if salary_range[1] < wanted_min or salary_range[0] > wanted_max:
            return "salary_mismatch"

    if target.education and job.education:
        candidate_level = _education_level(target.education)
        required_level = _education_level(job.education)
        if candidate_level is not None and required_level is not None and candidate_level < required_level:
            return "education_mismatch"

    wanted_experience_ranges = _wanted_experience(target)
    required_experience = _experience_range(job.experience)
    if wanted_experience_ranges and required_experience and not any(
        wanted[1] >= required_experience[0] and wanted[0] <= required_experience[1]
        for wanted in wanted_experience_ranges
    ):
        return "experience_mismatch"
    return None


def _city_matches(job_city: str, wanted_city: str) -> bool:
    wanted = _normalize(wanted_city).removesuffix("市")
    return bool(wanted and any(wanted in _normalize(city) for city in job_city.split("、")))


def _normalized_candidate_types(values) -> set[str]:
    result: set[str] = set()
    for value in values or []:
        normalized = _normalize(str(value))
        if any(token in normalized for token in ("实习", "intern")):
            result.add("internship")
        elif any(token in normalized for token in ("校招", "应届", "校园", "graduate", "campus")):
            result.add("campus")
        elif any(token in normalized for token in ("社招", "社会招聘", "experienced", "全职")):
            result.add("social")
    return result


def _infer_candidate_type(job) -> str:
    if job.candidate_channel != "unknown":
        return job.candidate_channel
    required_experience = _experience_range(job.experience)
    if required_experience and required_experience[0] >= 1:
        return "social"
    return "unknown"


def _is_low_quality_job(job) -> bool:
    title = _normalize(job.title)
    generic = ("下载app", "不错过boss", "boss每一条消息", "职位详情", "请登录", "登录boss", "首页")
    if not title or any(value in title for value in generic):
        return True
    return len((job.description or "").strip()) < 40


def _priority_label(score: float) -> str:
    if score >= 8:
        return "优先看"
    if score >= 5:
        return "值得看"
    return "补充判断"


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
        return RecommendationFreshness(status="new", label="最近 3 天有记录", days_old=days)
    if days <= 14:
        return RecommendationFreshness(status="recent", label="最近两周有记录", days_old=days)
    if days <= 45:
        return RecommendationFreshness(status="aging", label=f"最近记录距今 {days} 天", days_old=days)
    return RecommendationFreshness(status="stale", label=f"最近记录距今 {days} 天，需确认有效性", days_old=days)


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.lower())


def _normalize_title(value: str) -> str:
    normalized = re.sub(r"(高级|资深|初级|专家|工程师|顾问|校招|社招)", "", value, flags=re.IGNORECASE)
    return _normalize(normalized)


def _salary_range_k(value: str | None) -> tuple[float, float] | None:
    if not value:
        return None
    normalized = value.lower().replace(" ", "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*[-~至]\s*(\d+(?:\.\d+)?)\s*k", normalized)
    if match:
        return float(match.group(1)), float(match.group(2))
    match = re.search(r"(\d{4,6})\s*[-~至]\s*(\d{4,6})", normalized)
    if match:
        return float(match.group(1)) / 1000, float(match.group(2)) / 1000
    return None


def _education_level(value: str) -> int | None:
    normalized = _normalize(value)
    if "不限" in normalized:
        return 0
    for label, level in (("博士", 4), ("硕士", 3), ("本科", 2), ("大专", 1), ("专科", 1)):
        if label in normalized:
            return level
    return None


def _experience_range(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    normalized = value.replace(" ", "")
    if "不限" in normalized:
        return 0, 99
    if "在校" in normalized:
        return 0, 0
    if "应届" in normalized or "无经验" in normalized or "1年以内" in normalized:
        return 0, 1
    match = re.search(r"(\d+)\s*[-~至]\s*(\d+)\s*年", normalized)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(r"(\d+)\s*年(?:以上|及以上|\+)", normalized)
    if match:
        return int(match.group(1)), 99
    match = re.search(r"(\d+)\s*年", normalized)
    if match:
        years = int(match.group(1))
        return years, years
    return None
