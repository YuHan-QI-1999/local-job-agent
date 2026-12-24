from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from app.jobs.fields import extract_city, recruitment
from app.jobs.relevance import contains_term


SKILL_KEYWORDS = [
    "Python",
    "Java",
    "JavaScript",
    "TypeScript",
    "React",
    "Vue",
    "Node.js",
    "Go",
    "C++",
    "MySQL",
    "PostgreSQL",
    "Redis",
    "Kafka",
    "RabbitMQ",
    "Docker",
    "Kubernetes",
    "Linux",
    "Spring",
    "Spring Boot",
    "FastAPI",
    "Django",
    "Flask",
    "AWS",
    "Azure",
    "GCP",
    "LLM",
    "RAG",
    "机器学习",
    "深度学习",
    "推荐系统",
    "数据分析",
    "SQL",
]


# Common mainland employers whose public-facing brand names do not necessarily
# end in “公司/集团”. Keep this deliberately small and exact: it improves
# deterministic local parsing without turning company detection into fuzzy NER.
KNOWN_COMPANIES = [
    "字节跳动",
    "阿里巴巴",
    "蚂蚁集团",
    "哔哩哔哩",
    "小红书",
    "拼多多",
    "腾讯",
    "美团",
    "百度",
    "京东",
    "华为",
    "小米",
    "快手",
    "网易",
    "滴滴",
]


@dataclass
class ParsedJob:
    title: str
    company_name_raw: str | None = None
    location: str | None = None
    city: str | None = None
    salary_text: str | None = None
    education: str | None = None
    experience: str | None = None
    job_type: str | None = None
    description: str = ""
    duties: list[str] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    nice_to_have: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)


def extract_skills(text: str) -> list[str]:
    return [skill for skill in SKILL_KEYWORDS if contains_term(text, skill)]


def split_bullets(section: str) -> list[str]:
    lines = [line.strip(" -•\t\r") for line in section.splitlines()]
    return [line for line in lines if len(line) >= 2]


def extract_section(text: str, headings: list[str], stop_headings: list[str]) -> list[str]:
    for heading in headings:
        pattern = re.compile(rf"{re.escape(heading)}[:：]?\s*(.*)", re.IGNORECASE | re.DOTALL)
        match = pattern.search(text)
        if not match:
            continue
        body = match.group(1)
        stop_positions = []
        for stop in stop_headings:
            stop_match = re.search(rf"\n\s*{re.escape(stop)}[:：]?", body, re.IGNORECASE)
            if stop_match:
                stop_positions.append(stop_match.start())
        if stop_positions:
            body = body[: min(stop_positions)]
        return split_bullets(body)
    return []


def first_match(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(0)
    return None


def extract_company_name(text: str) -> str | None:
    explicit = re.match(r"^公司[：:]\s*([^\n|｜]{2,48})", text)
    if explicit:
        return explicit[1].strip()
    for company in KNOWN_COMPANIES:
        if company in text:
            return company

    labelled = re.search(r"(?:公司|企业|雇主)[:：]\s*([^\n|｜]{2,48})", text, re.IGNORECASE)
    if labelled:
        return labelled.group(1).strip(" -—·")

    english_match = re.search(
        r"\b([A-Z][A-Za-z0-9&.\- ]{1,48}(?:Inc|Corp|Company|Ltd|Limited|Group|Tech|Technology))\b",
        text,
    )
    if english_match:
        return english_match.group(1).strip()

    chinese_match = re.search(
        r"([\u4e00-\u9fa5A-Za-z0-9]+(?:科技|集团|公司|有限|网络|信息|数据)[\u4e00-\u9fa5A-Za-z0-9]*)",
        text,
    )
    return chinese_match.group(1) if chinese_match else None


def parse_job_text(text: str, fallback_title: str = "Untitled Job") -> ParsedJob:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = fallback_title
    for line in lines[:8]:
        if re.match(r"^(?:公司|工作地点|地点|城市)\s*[：:]", line):
            continue
        if len(line) <= 80 and not re.search(r"\d+\s*[kK]|薪|工资|地点|城市", line):
            title = line
            break

    salary = first_match(text, [r"\d{1,3}\s*[-~]\s*\d{1,3}\s*[kK]", r"\d{4,6}\s*[-~]\s*\d{4,6}"])
    education = first_match(text, [
        r"学历不限", *(level + r"(?!\s*(?:优先|更佳))" for level in ("大专", "本科", "硕士", "博士")),
    ])
    # Keep graduation/calendar years such as “2026年9月” out of work
    # experience.  Real experience ranges in job descriptions are normally
    # one or two digits.
    experience = first_match(text, [
        r"(?<!\d)\d{1,2}\s*[-~至]\s*\d{1,2}\s*年",
        r"(?<!\d)\d{1,2}\s*年(?:及?以上)?",
        "经验不限", "应届",
    ])
    job_type = recruitment(title, text).label
    city = extract_city(text)

    all_headings = [
        "岗位职责",
        "工作职责",
        "职位描述",
        "岗位描述",
        "工作内容",
        "任职要求",
        "岗位要求",
        "职位要求",
        "任职资格",
        "加分项",
        "优先条件",
        "优先考虑",
    ]
    duties = extract_section(text, ["岗位职责", "工作职责", "职位描述", "岗位描述", "工作内容"], all_headings)
    requirements = extract_section(text, ["任职要求", "岗位要求", "职位要求", "任职资格"], all_headings)
    nice_to_have = extract_section(text, ["加分项", "优先条件", "优先考虑"], all_headings)

    company = extract_company_name(text)

    return ParsedJob(
        title=title,
        company_name_raw=company,
        location=city,
        city=city,
        salary_text=salary,
        education=education,
        experience=experience,
        job_type=job_type,
        description=text,
        duties=duties[:20],
        requirements=requirements[:30],
        nice_to_have=nice_to_have[:20],
        skills=extract_skills(text),
    )


def list_to_json(values: list[str]) -> str:
    return json.dumps(values, ensure_ascii=False)
