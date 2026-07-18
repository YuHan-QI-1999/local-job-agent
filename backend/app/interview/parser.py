from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.jobs.parser import extract_skills


STAGE_PATTERNS = {
    "笔试": ["笔试", "在线测评", "测评", "机试", "coding test"],
    "一面": ["一面", "第一轮", "初面", "技术一面"],
    "二面": ["二面", "第二轮", "技术二面"],
    "三面": ["三面", "第三轮"],
    "HR面": ["HR", "hr", "人力", "薪资沟通"],
    "主管面": ["主管面", "leader", "Leader", "经理面"],
}

TOPIC_ALIASES = {
    "算法": ["算法", "leetcode", "力扣", "动态规划", "二叉树", "链表", "排序"],
    "项目深挖": ["项目", "项目难点", "项目亮点", "深挖", "架构"],
    "数据库": ["数据库", "MySQL", "PostgreSQL", "索引", "事务", "MVCC", "SQL"],
    "缓存": ["Redis", "缓存", "缓存一致性", "热点 key"],
    "并发": ["并发", "线程", "线程池", "锁", "JVM"],
    "计算机网络": ["网络", "TCP", "HTTP", "HTTPS", "DNS"],
    "操作系统": ["操作系统", "Linux", "进程", "内存"],
    "系统设计": ["系统设计", "秒杀", "短链", "分布式", "消息队列"],
}


@dataclass
class ParsedInterview:
    company: str | None = None
    role: str | None = None
    stages: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    confidence_score: float = 0.5


def parse_interview_text(text: str, title: str = "") -> ParsedInterview:
    stages = extract_stages(text)
    topics = extract_topics(text)
    questions = extract_questions(text)
    company = extract_company(text, title)
    role = extract_role(text, title)
    confidence = compute_confidence(stages, topics, questions)
    return ParsedInterview(
        company=company,
        role=role,
        stages=stages,
        topics=topics,
        questions=questions,
        confidence_score=confidence,
    )


def extract_stages(text: str) -> list[str]:
    found = []
    for stage, patterns in STAGE_PATTERNS.items():
        if any(pattern in text for pattern in patterns):
            found.append(stage)
    return found


def extract_topics(text: str) -> list[str]:
    found = []
    lower = text.lower()
    for topic, aliases in TOPIC_ALIASES.items():
        if any(alias.lower() in lower for alias in aliases):
            found.append(topic)
    for skill in extract_skills(text):
        if skill not in found:
            found.append(skill)
    return found


def extract_questions(text: str) -> list[str]:
    questions = []
    for raw_line in text.splitlines():
        line = raw_line.strip(" -•\t")
        if not line:
            continue
        looks_like_question = "?" in line or "？" in line or re.match(r"^(Q|q|问题|问)[:：]", line)
        if looks_like_question and len(line) <= 180:
            questions.append(line)
    return dedupe_keep_order(questions)[:30]


def extract_company(text: str, title: str) -> str | None:
    combined = f"{title}\n{text}"
    english_match = re.search(r"\b([A-Z][A-Za-z0-9&.\- ]{1,48}(?:Inc|Corp|Company|Ltd|Limited|Group|Tech|Technology))\b", combined)
    if english_match:
        return english_match.group(1).strip()
    match = re.search(r"([\u4e00-\u9fa5A-Za-z0-9]+(?:科技|集团|公司|有限|网络|信息|数据|字节|腾讯|阿里|美团|百度|京东)[\u4e00-\u9fa5A-Za-z0-9]*)", combined)
    return match.group(1) if match else None


def extract_role(text: str, title: str) -> str | None:
    combined = f"{title}\n{text}"
    for role in ["Backend", "Frontend", "Data Analyst", "Product Manager", "QA", "Testing", "Machine Learning", "Algorithm"]:
        if role.lower() in combined.lower():
            return role
    for role in ["后端", "前端", "算法", "数据分析", "产品经理", "运营", "测试", "客户端", "Java", "Python", "Go"]:
        if role in combined:
            return role
    return None


def compute_confidence(stages: list[str], topics: list[str], questions: list[str]) -> float:
    score = 0.25
    if stages:
        score += 0.25
    if topics:
        score += 0.25
    if questions:
        score += 0.15
    if len(questions) >= 3:
        score += 0.1
    return min(1.0, round(score, 3))


def dedupe_keep_order(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result
