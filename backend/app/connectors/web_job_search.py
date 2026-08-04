from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from html import unescape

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
        try:
            payload = self.request_search(base_url, search_text, language=language, time_range=time_range)
            return normalize_search_results(payload, max_results=max_results)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as local_error:
            if query.filters.get("allow_public_fallback", True) is False:
                raise
            try:
                return self.request_public_search(
                    search_text, max_results=max_results,
                    sites=[str(site).strip().lower() for site in query.filters.get("sites", []) or [] if str(site).strip()],
                )
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, ET.ParseError) as public_error:
                raise RuntimeError(
                    "公开搜索不可用：本地搜索服务未启动，公网备用搜索也连接失败。"
                    f"本地错误：{local_error}；备用错误：{public_error}"
                ) from public_error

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

    def request_public_search(self, query: str, max_results: int, sites: list[str] | None = None) -> list[SearchResult]:
        """Search public indexes directly when the optional local SearXNG service is absent."""
        errors: list[Exception] = []
        for provider in (self._search_bing_rss, self._search_duckduckgo_html):
            try:
                results = provider(query, max_results)
                if sites:
                    results = [result for result in results if _url_matches_sites(result.url or "", sites)]
                if results:
                    return results[:max_results]
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, ET.ParseError) as exc:
                errors.append(exc)
        if errors:
            raise errors[-1]
        return []

    def _search_bing_rss(self, query: str, max_results: int) -> list[SearchResult]:
        url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 LocalJobAgent/0.1"})
        with urllib.request.urlopen(request, timeout=20) as response:
            root = ET.fromstring(read_bounded(response))
        results: list[SearchResult] = []
        for item in root.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            if not _public_result_url(link):
                continue
            results.append(SearchResult(
                title=(item.findtext("title") or link).strip(), url=link,
                source_type="job_board", snippet=(item.findtext("description") or "").strip(),
                metadata={"engine": "bing_rss", "fallback": True},
            ))
            if len(results) >= max_results:
                break
        return results

    def _search_duckduckgo_html(self, query: str, max_results: int) -> list[SearchResult]:
        url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 LocalJobAgent/0.1"})
        with urllib.request.urlopen(request, timeout=20) as response:
            html = read_bounded(response).decode("utf-8", errors="replace")
        results: list[SearchResult] = []
        seen: set[str] = set()
        pattern = re.compile(r'(?is)<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>')
        for match in pattern.finditer(html):
            raw_url = unescape(match.group(1))
            parsed = urllib.parse.urlparse(raw_url)
            params = urllib.parse.parse_qs(parsed.query)
            link = params.get("uddg", [raw_url])[0]
            title = re.sub(r"<[^>]+>", "", unescape(match.group(2))).strip()
            if link in seen or not _public_result_url(link):
                continue
            seen.add(link)
            results.append(SearchResult(
                title=title or link, url=link, source_type="job_board",
                metadata={"engine": "duckduckgo_html", "fallback": True},
            ))
            if len(results) >= max_results:
                break
        return results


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


def _public_result_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname)


def _url_matches_sites(url: str, sites: list[str]) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == site or host.endswith(f".{site}") for site in sites)
