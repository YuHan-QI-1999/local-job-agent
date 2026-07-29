from __future__ import annotations

import re
import urllib.request

from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceRef
from app.connectors.company_career import extract_links, looks_like_job_link, normalize_keywords, same_origin
from app.connectors.url import UrlConnector
from app.connectors.http_safety import read_bounded, validate_public_http_url


class JobBoardConnector(UrlConnector):
    name = "job_board_url"
    source_type = "job_board"
    risk_level = "cautious"


class JobBoardSearchConnector(JobBoardConnector):
    name = "job_board_search"
    risk_level = "cautious_public_listing"

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        start_urls = query.filters.get("start_urls") or []
        max_results = int(query.filters.get("max_results", 20))
        keywords = normalize_keywords([query.keyword, *query.filters.get("keywords", [])])
        results: list[SearchResult] = []
        seen: set[str] = set()
        for start_url in start_urls:
            html = self.fetch_html(start_url)
            for link in extract_links(start_url, html):
                if not link.url or link.url in seen:
                    continue
                if not same_origin(start_url, link.url):
                    continue
                if not looks_like_job_link(link.url, link.title, keywords):
                    continue
                seen.add(link.url)
                results.append(
                    SearchResult(
                        title=link.title or link.url,
                        url=link.url,
                        source_type=self.source_type,
                        snippet=link.title,
                        metadata={"start_url": start_url, "connector": self.name},
                    )
                )
                if len(results) >= max_results:
                    return results
        return results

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

    def fetch_html(self, url: str) -> str:
        validate_public_http_url(url)
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "LocalJobAgent/0.1 (+user-provided public job listing discovery)"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            validate_public_http_url(response.geturl() if hasattr(response, "geturl") else url)
            content_type = response.headers.get("content-type", "")
            raw = read_bounded(response)
        encoding = "utf-8"
        match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
        if match:
            encoding = match.group(1)
        return raw.decode(encoding, errors="replace")
