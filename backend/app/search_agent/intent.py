from __future__ import annotations

import json
import re

from app.llm.client import ModelConnection, ModelConnectionError, chat_completion
from app.llm.providers import get_provider_preset
from app.llm.secrets import get_api_key
from app.schemas.search_agent import SearchIntentRequest, SearchIntentResponse
from app.settings.model_settings import ensure_default_model_settings


CITY_NAMES = (
    "北京", "上海", "广州", "深圳", "杭州", "南京", "苏州", "成都", "重庆", "武汉",
    "西安", "天津", "长沙", "合肥", "郑州", "青岛", "厦门", "大连", "宁波", "无锡",
)
EXPERIENCE_OPTIONS = ("在校生", "应届生", "经验不限", "1年以内", "1-3年", "3-5年", "5-10年", "10年以上")
COMPANY_SIZE_OPTIONS = ("0-20人", "20-99人", "100-499人", "500-999人", "1000-9999人", "10000人以上")


def analyze_search_intent(payload: SearchIntentRequest) -> SearchIntentResponse:
    baseline = _local_intent(payload.text)
    settings = ensure_default_model_settings()
    preset = get_provider_preset(settings["provider"])
    api_key = get_api_key(settings["provider"])
    reason: str | None = None
    ai_enhanced = False
    enhanced: dict = {}

    if preset.region != "local" and not settings["allow_remote_evidence"]:
        reason = "remote_preference_permission_not_granted"
    elif preset.requires_api_key and not api_key:
        reason = "api_key_not_configured"
    else:
        try:
            enhanced = _request_ai_intent(payload.text, settings, api_key)
            ai_enhanced = True
        except (ModelConnectionError, ValueError, json.JSONDecodeError):
            reason = "model_request_failed"

    def merged_list(field: str, limit: int = 12) -> list[str]:
        return _dedupe([*baseline.get(field, []), *enhanced.get(field, [])])[:limit]

    experiences = [value for value in merged_list("experiences", 8) if value in EXPERIENCE_OPTIONS]
    if not experiences:
        legacy_experience = _allowed_value(enhanced.get("experience") or baseline.get("experience"), EXPERIENCE_OPTIONS)
        experiences = [legacy_experience] if legacy_experience else []
    # Explicit channel choices and exclusions cannot be widened by a suggestion.
    candidate_types = baseline["candidate_types"]
    if not candidate_types and not _CHANNEL.search(payload.text):
        proposed = merged_list("candidate_types") or [enhanced.get("candidate_type")]
        candidate_types = [value for value in proposed if value in _CHANNELS]
    job_type = baseline["job_type"] or _allowed_value(enhanced.get("job_type"), ("全职", "兼职", "实习"))
    if job_type == "实习" and candidate_types and candidate_types != ["实习"]:
        job_type = None
    company_sizes = [value for value in merged_list("company_sizes", 6) if value in COMPANY_SIZE_OPTIONS]
    if _OPEN_SIZE.search(payload.text):
        company_sizes = []
    excluded = [word for word in merged_list("exclude_keywords", 16) if not _CHANNEL.search(word)]
    summary = _summary(merged_list("cities", 8), experiences, candidate_types, job_type, company_sizes)
    return SearchIntentResponse(
        summary=summary, roles=merged_list("roles", 8), cities=merged_list("cities", 8),
        company_sizes=company_sizes, experience=experiences[0] if experiences else None, experiences=experiences,
        candidate_type=candidate_types[0] if candidate_types else None, candidate_types=candidate_types,
        job_type=job_type, industries=merged_list("industries", 8),
        include_keywords=merged_list("include_keywords", 16),
        exclude_keywords=excluded, ai_enhanced=ai_enhanced,
        analysis_reason=reason,
    )


def _request_ai_intent(text: str, settings: dict, api_key: str | None) -> dict:
    prompt = (
        "把用户的自然语言求职要求整理为可编辑筛选条件。不得添加用户没有表达或无法合理推出的限制。"
        "输出严格 JSON：summary、roles、cities、company_sizes、experiences、candidate_types、job_type、"
        "industries、include_keywords、exclude_keywords。数组字段使用字符串数组。"
        f"experiences 只能是由 {list(EXPERIENCE_OPTIONS)} 组成的字符串数组；"
        "candidate_types 只能是由社招、校招、实习组成的字符串数组；job_type 只能是全职、兼职、实习或 null；"
        f"company_sizes 只能取自 {list(COMPANY_SIZE_OPTIONS)}。\n用户原话：{text}"
    )
    reply = chat_completion(
        ModelConnection(provider=settings["provider"], base_url=settings["base_url"], model=settings["model"], api_key=api_key),
        [{"role": "system", "content": "只输出严格 JSON，不要 Markdown。"}, {"role": "user", "content": prompt}],
        max_tokens=900,
    ).strip()
    if reply.startswith("```"):
        reply = reply.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    result = json.loads(reply)
    if not isinstance(result, dict):
        raise ValueError("search intent must be an object")
    return result


_CHANNELS = ("校招", "实习", "社招")
_CHANNEL = re.compile(r"校园招聘|校招|应届|毕业生|实习(?!经验|经历)|社会招聘|社招")
_EXCLUSION = re.compile(r"不要|排除|不考虑|拒绝|不接受|去掉|移除|不看|不投")
_OPEN_SIZE = re.compile(
    r"(?:规模|人数|大小)(?:都)?不限|不限(?:公司)?(?:规模|大小|人数)|"
    r"(?:小公司|小团队|创业公司|大公司|大厂).{0,6}(?:也(?:可以|能|行)|都行|都可以)|"
    r"(?:不一定|不必|不要求|不限于|不局限).{0,6}(?:大公司|大厂|小公司)"
)


def _channel_constraints(text: str) -> tuple[list[str], list[str]]:
    selected, rejected, keywords = set(), set(), []
    for clause in re.split(r"[，,。；;\n]|(?:但|只)(?=看|找|投|要)", text):
        negative = _EXCLUSION.search(clause)
        for match in _CHANNEL.finditer(clause):
            channel = match[0]
            if channel not in _CHANNELS:
                channel = "社招" if channel == "社会招聘" else "校招"
            removed = negative and (negative.start() < match.start() or
                                    re.match(r"\s*(?:岗位|职位|生)?(?:去掉|移除|不要|排除)", clause[match.end():]))
            (rejected if removed else selected).add(channel)
        if negative:
            for term in re.split(r"[、和及/]", clause[negative.end():]):
                term = term.strip(" 吧啊哦了")
                if term and not _CHANNEL.search(term) and len(term) <= 24:
                    keywords.append(term)
    # The target schema uses an allow-list, including for exclusion-only requests.
    allowed = selected or (set(_CHANNELS) if rejected else set())
    return [c for c in _CHANNELS if c in allowed - rejected], _dedupe(keywords)


def _summary(cities, experiences, candidate_types, job_type, company_sizes):
    parts = [f"地点：{'、'.join(cities)}" if cities else "地点未限定"]
    if experiences:
        parts.append(f"经验：{'、'.join(experiences)}")
    if candidate_types or job_type:
        parts.append(f"求职类型：{'、'.join(candidate_types) or job_type}")
    if company_sizes:
        parts.append(f"公司规模：{'、'.join(company_sizes)}")
    return "；".join(parts) + "。请检查后再保存。"


def _local_intent(text: str) -> dict:
    lowered = text.lower()
    cities = [city for city in CITY_NAMES if city in text]
    roles = [role for role in ("后端开发", "前端开发", "大模型应用开发", "算法工程师", "数据分析", "产品经理", "测试开发", "运维") if role in text]
    if re.search(r"agent|智能体", lowered):
        roles.append("AI Agent开发")
    if re.search(r"ai\s*测试|ai\s*评测|模型测试", lowered):
        roles = [r for r in roles if r != "测试开发"] + ["AI测试开发"]
    if re.search(r"llm应用|rag开发|ai应用", lowered) and "大模型应用开发" not in roles:
        roles.append("大模型应用开发")
    if "后端" in text and "后端开发" not in roles:
        roles.append("后端开发")
    if "前端" in text and "前端开发" not in roles:
        roles.append("前端开发")
    experiences = [value for value in EXPERIENCE_OPTIONS if value in text]
    if not experiences:
        match = re.search(r"(\d+)\s*[-至到]\s*(\d+)\s*年", text)
        if match:
            experiences = [_experience_bucket(int(match.group(1)), int(match.group(2)))]
        elif "不限经验" in text or "经验不限" in text:
            experiences = ["经验不限"]
    candidate_types, exclude_keywords = _channel_constraints(text)
    job_type = "实习" if candidate_types == ["实习"] else next(
        (kind for kind in ("兼职", "全职") if kind in text), None
    )
    company_sizes: list[str] = []
    if _OPEN_SIZE.search(text):
        company_sizes = []
    elif any(word in text for word in ("大厂", "大公司", "万人以上")):
        company_sizes = ["10000人以上"]
    elif any(word in text for word in ("中型公司", "中等规模")):
        company_sizes = ["100-499人", "500-999人"]
    elif any(word in text for word in ("创业公司", "小公司", "小团队")):
        company_sizes = ["0-20人", "20-99人"]
    else:
        company_sizes = [value for value in COMPANY_SIZE_OPTIONS if value in text]
    industries = [name for name in ("互联网", "人工智能", "金融科技", "电商", "游戏", "教育", "医疗", "制造业") if name in text]
    if "医疗器械" in text:
        industries = [s for s in industries if s != "医疗"] + ["医疗器械"]
    if "具身智能" in text:
        industries.append("具身智能")
    include_keywords = [token for token in ("Python", "Java", "Go", "React", "Vue", "RAG", "Agent", "LLM", "Redis", "MySQL", "Spring Boot") if token.lower() in lowered]
    return {
        "summary": _summary(cities, experiences, candidate_types, job_type, company_sizes),
        "roles": roles, "cities": cities,
        "company_sizes": company_sizes, "experience": experiences[0] if experiences else None,
        "experiences": experiences, "candidate_type": candidate_types[0] if candidate_types else None,
        "candidate_types": candidate_types,
        "job_type": job_type, "industries": industries, "include_keywords": include_keywords,
        "exclude_keywords": _dedupe(exclude_keywords),
    }


def _experience_bucket(start: int, end: int) -> str:
    if end <= 1:
        return "1年以内"
    if start <= 1 and end <= 3:
        return "1-3年"
    if start <= 3 and end <= 5:
        return "3-5年"
    if start <= 5 and end <= 10:
        return "5-10年"
    return "10年以上"


def _allowed_value(value, allowed: tuple[str, ...]) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text if text in allowed else None


def _dedupe(values) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        text = str(value).strip()
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result
