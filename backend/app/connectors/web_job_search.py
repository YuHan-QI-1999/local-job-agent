from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceConnector, SourceRef
from app.connectors.url import UrlConnector
from app.connectors.http_safety import read_bounded


DEFAULT_SEARCH_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_JOB_TERMS = ["招聘", "岗位", "职位", "job", "career", "hiring"]


class WebJobSearchConnector(SourceConnector):
    name = "web_job_search"
    source_type = "job_board"
    risk_level = "user_configured_search_api"

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        search_text = build_search_text(query)
        max_results = int(query.filters.get("max_results", 20))
        base_url = str(query.filters.get("search_base_url") or os.environ.get("LOCAL_JOB_AGENT_SEARCH_BASE_URL") or DEFAULT_SEARCH_BASE_URL)
        language = str(query.filters.get("language") or "zh-CN")
        time_range = str(query.filters.get("time_range") or "")
        payload = self.request_search(base_url, search_text, language=language, time_range=time_range)
        return normalize_search_results(payload, max_results=max_results)

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        result = await UrlConnector().fetch(ref)
        return RawFetchResult(
            title=result.title,
            text=result.text,
            source_url=result.source_url,
            source_type=self.source_type,
            item_type=str(ref.metadata.get("item_type", "job_post")),
            metadata={**result.metadata, "connector": self.name},
            raw_content=result.raw_content,
            raw_content_type=result.raw_content_type,
        )

    def request_search(self, base_url: str, query: str, language: str, time_range: str) -> dict:
        params = {
            "q": query,
            "format": "json",
            "language": language,
        }
        if time_range:
            params["time_range"] = time_range
        url = urllib.parse.urljoin(base_url.rstrip("/") + "/", "search") + "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "LocalJobAgent/0.1 (+user-configured web job search)"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(read_bounded(response).decode("utf-8"))


def build_search_text(query: SearchQuery) -> str:
    filters = query.filters
    parts = [query.keyword.strip()]
    for key in ("role", "city", "company", "candidate_type", "job_type", "salary", "experience", "education"):
        value = str(filters.get(key) or "").strip()
        if value:
            parts.append(value)
    for key in ("candidate_types", "experiences"):
        for value in filters.get(key, []) or []:
            if str(value).strip():
                parts.append(str(value).strip())
    if not any(term.lower() in " ".join(parts).lower() for term in DEFAULT_JOB_TERMS):
        parts.extend(["招聘", "岗位"])
    for site in filters.get("sites", []) or []:
        site_value = str(site).strip()
        if site_value:
            parts.append(f"site:{site_value}")
    for excluded in filters.get("exclude_keywords", []) or []:
        excluded_value = str(excluded).strip()
        if excluded_value:
            parts.append(f"-{excluded_value}")
    for key in ("industries", "company_sizes", "work_modes"):
        for value in filters.get(key, []) or []:
            if str(value).strip():
                parts.append(str(value).strip())
    return " ".join(part for part in parts if part)


def normalize_search_results(payload: dict, max_results: int) -> list[SearchResult]:
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        return []
    results: list[SearchResult] = []
    seen: set[str] = set()
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url or url in seen:
            continue
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            continue
        seen.add(url)
        results.append(
            SearchResult(
                title=str(item.get("title") or url),
                url=url,
                source_type="job_board",
                snippet=str(item.get("content") or item.get("snippet") or ""),
                metadata={"engine": item.get("engine"), "score": item.get("score")},
            )
        )
        if len(results) >= max_results:
            return results
    return results
