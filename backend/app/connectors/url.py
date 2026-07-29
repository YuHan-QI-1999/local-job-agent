from __future__ import annotations

import re
import urllib.request
from html import unescape

from app.connectors.base import RawFetchResult, SourceConnector, SourceRef
from app.connectors.http_safety import read_bounded, validate_public_http_url


class UrlConnector(SourceConnector):
    name = "url"
    source_type = "web_page"
    risk_level = "safe"

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        if not ref.url:
            raise ValueError("url connector requires url")
        validate_public_http_url(ref.url)
        request = urllib.request.Request(
            ref.url,
            headers={
                "User-Agent": "LocalJobAgent/0.1 (+local-first evidence import)",
            },
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            validate_public_http_url(response.geturl() if hasattr(response, "geturl") else ref.url)
            content_type = response.headers.get("content-type", "")
            raw = read_bounded(response)
        encoding = "utf-8"
        match = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
        if match:
            encoding = match.group(1)
        html = raw.decode(encoding, errors="replace")
        text = html_to_text(html)
        return RawFetchResult(
            title=ref.title or guess_title(html) or ref.url,
            text=text,
            source_url=ref.url,
            source_type=self.source_type,
            item_type=str(ref.metadata.get("item_type", "web_page")),
            metadata={"content_type": content_type, **ref.metadata},
            raw_content=html,
            raw_content_type="html",
        )


def guess_title(html: str) -> str | None:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    return normalize_space(unescape(strip_tags(match.group(1))))


def html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript).*?>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</(p|div|li|h[1-6]|tr|section|article)>", "\n", html)
    text = strip_tags(html)
    lines = [normalize_space(unescape(line)) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def strip_tags(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value)


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
