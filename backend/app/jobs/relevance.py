"""Deterministic matching shared by collection, local search and recommendations."""
from __future__ import annotations

import re
from functools import lru_cache


@lru_cache(maxsize=512)
def _pattern(term: str) -> re.Pattern:
    # Keep technical punctuation and ASCII word boundaries, including next to Chinese.
    parts = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+|[^\s]", term.lower())
    pattern = r"\s*".join(map(re.escape, parts))
    if re.match(r"[a-z0-9]", term, re.I):
        pattern = r"(?<![a-z0-9])" + pattern
    if re.search(r"[a-z0-9+#]$", term, re.I):
        pattern += r"(?![a-z0-9+#])"
    return re.compile(pattern, re.I)


def contains_term(text: str, term: str) -> bool:
    term = term.strip()
    if term.lower() == "go":
        return bool(_pattern("Go").search(text) or _pattern("Golang").search(text))
    return bool(term and _pattern(term).search(text))


def canonical_role(text: str) -> str:
    text = re.sub(r"\bback[- ]?end\b", "后端", text, flags=re.I | re.ASCII)
    text = re.sub(r"\bfront[- ]?end\b", "前端", text, flags=re.I | re.ASCII)
    return text.replace("服务端", "后端").replace("后台开发", "后端开发").replace("研发", "开发")


def title_matches_role(title: str, role: str) -> bool:
    title, role = canonical_role(title), canonical_role(role.strip())
    if contains_term(title, role):
        return True
    # A role such as 后端开发工程师 can also appear as 后端实习生 or 后端方向.
    stem = role.removesuffix("工程师").strip()
    if len(stem) >= 2 and contains_term(title, stem):
        return True
    if stem in {"后端开发", "前端开发", "全栈开发"}:
        return stem[:2] in title and any(word in title.lower() for word in (
            "开发", "工程师", "实习", "方向", "架构", "engineer", "developer",
        ))
    return False


def ai_role_evidence(title: str, description: str, roles: list[str]) -> tuple[int, str] | None:
    """Look for engineering work in the role or duties, never in the skills wishlist."""
    # An application domain after an engineering title can be e.g. （销售运营）.
    role_title = re.sub(r"(?<=工程师)\s*[（(][^()（）]*[)）]$", "", title)
    if re.search(r"产品经理|产品实习|售前|销售|运营|市场|视觉设计|培训运营|人力|财务", role_title):
        return None
    duties = re.split(r"任职要求|职位要求|任职资格|岗位要求|加分项", description)[0]
    duties = re.split(r"岗位职责|职位描述|工作职责|工作内容", duties, maxsplit=1)[-1]
    duties = "\n".join(
        clause for clause in re.split(r"[。；\n]", duties)
        if not re.search(r"熟悉|掌握|优先考虑|探索前沿|探索.{0,20}等技术", clause)
    )
    agent = r"(?<![a-z])agent(?![a-z])|智能体(?!验)"
    app = r"(?:大模型|LLM|AI)\s*应用|(?<![a-z])RAG(?![a-z])|检索增强生成"
    test = r"评测|测评|测试|benchmark"
    work = r"设计|研发|开发|实现|搭建|构建|编排|落地"
    def near(a, b, text):
        return re.search(rf"(?:{a})[^。；\n]{{0,22}}(?:{b})|(?:{b})[^。；\n]{{0,22}}(?:{a})", text, re.I)
    if "AI测试开发" in roles:
        if "模型测试开发" in title or near(test, rf"{agent}|(?<![a-z])AI(?![a-z])|大模型|语言模型|LLM", title):
            return 8, "标题明确涉及 AI 测试或评测"
        if re.search(test, title, re.I) and near(test, rf"{agent}|大模型|LLM", duties):
            return 6, "测试岗位职责涉及智能体或大模型评测"
    if "AI Agent开发" in roles:
        if re.search(agent, title, re.I) and re.search(r"后训练|强化学习算法", duties) and "算法" in title:
            return 3, "涉及智能体，偏模型训练与算法研究"
        if re.search(agent, title, re.I) and re.search(r"开发|算法|工程师|研发", title) and not re.search(test, title, re.I):
            return 8, "标题明确涉及智能体研发"
        if re.search(r"开发|研发|工程师|集成|算法", title) and near(agent, work, duties) and re.search(
            rf"(?:{agent}).{{0,10}}(?:开发|系统|设计|搭建|平台|应用|编排|落地|研发|化建设)|"
            rf"(?:搭建|开发|构建|实现)[^，。；\n]{{0,18}}(?:{agent})|工具调用|记忆管理|MCP", duties, re.I
        ):
            if re.search(r"视觉.{0,12}Demo|目标检测", duties, re.I):
                return 2, "含智能体集成，主要涉及视觉开发"
            return 5, "职责包含智能体设计或开发"
    if "大模型应用开发" in roles:
        if re.search(app, title, re.I) and (len(duties) < 80 or re.search(rf"{app}|{agent}|大模型|LLM", duties, re.I)):
            if re.search(r"数据平台|数据湖|数据采集.{0,8}训练", duties):
                return 3, "涉及 AI 应用，另有数据工程或训练任务"
            return 7, "标题及职责指向 AI 应用"
        if re.search(r"开发|工程师|算法", title) and near(app, work, duties) and not re.search(r"数据基础|数据仓库", duties):
            if "全栈" in duties and "平台" in title:
                return 2, "平台全栈开发，包含大模型应用任务"
            return 5, "职责包含模型应用或检索增强开发"
    return None
