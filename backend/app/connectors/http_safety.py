from __future__ import annotations

import ipaddress
import os
import urllib.parse


MAX_RESPONSE_BYTES = 5 * 1024 * 1024


def validate_public_http_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("only absolute http/https URLs are allowed")
    hostname = parsed.hostname.lower().rstrip(".")
    if os.environ.get("LOCAL_JOB_AGENT_ALLOW_PRIVATE_URLS") == "1":
        return url
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".localhost"):
        raise ValueError("local addresses are not allowed for evidence collection")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return url
    if not address.is_global:
        raise ValueError("private, loopback, link-local, and reserved addresses are not allowed")
    return url


def read_bounded(response, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise ValueError(f"response exceeds {max_bytes} byte collection limit")
        except ValueError as exc:
            if "exceeds" in str(exc):
                raise
    raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"response exceeds {max_bytes} byte collection limit")
    return raw
