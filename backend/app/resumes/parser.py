from __future__ import annotations

import re

from app.jobs.parser import extract_skills


def parse_resume_profile(text: str) -> dict:
    skills = extract_skills(text)
    education = []
    for keyword in ["博士", "硕士", "本科", "大专"]:
        if keyword in text:
            education.append(keyword)
    years = re.findall(r"(\d+)\s*年", text)
    return {
        "skills": skills,
        "education": education,
        "years_mentions": years,
        "summary": text[:300],
    }

