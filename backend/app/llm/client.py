from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from app.llm.providers import get_provider_preset


class ModelConnectionError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelConnection:
    provider: str
    base_url: str
    model: str
    api_key: str | None = None
    timeout: float = 30


def _join_url(base_url: str, path: str) -> str:
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def _post(url: str, payload: dict, headers: dict[str, str], timeout: float) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace")
        raise ModelConnectionError(f"模型服务返回 HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise ModelConnectionError(f"无法连接模型服务：{exc}") from exc


def chat_completion(connection: ModelConnection, messages: list[dict[str, str]], max_tokens: int = 512) -> str:
    preset = get_provider_preset(connection.provider)
    if preset.requires_api_key and not connection.api_key:
        raise ModelConnectionError("请先保存 API Key")
    if not connection.base_url.strip() or not connection.model.strip():
        raise ModelConnectionError("服务地址和模型名称不能为空")

    if preset.api_format == "anthropic":
        system = "\n".join(item["content"] for item in messages if item.get("role") == "system")
        ordinary_messages = [item for item in messages if item.get("role") != "system"]
        payload = {"model": connection.model, "messages": ordinary_messages, "max_tokens": max_tokens}
        if system:
            payload["system"] = system
        response = _post(
            _join_url(connection.base_url, "v1/messages"), payload,
            {"x-api-key": connection.api_key or "", "anthropic-version": "2023-06-01"}, connection.timeout,
        )
        blocks = response.get("content") or []
        return "".join(str(item.get("text", "")) for item in blocks if isinstance(item, dict)).strip()

    if preset.api_format == "ollama":
        response = _post(
            _join_url(connection.base_url, "api/chat"),
            {"model": connection.model, "messages": messages, "stream": False}, {}, connection.timeout,
        )
        return str((response.get("message") or {}).get("content") or "").strip()

    headers = {"Authorization": f"Bearer {connection.api_key}"} if connection.api_key else {}
    response = _post(
        _join_url(connection.base_url, "chat/completions"),
        {"model": connection.model, "messages": messages, "max_tokens": max_tokens, "stream": False},
        headers, connection.timeout,
    )
    choices = response.get("choices") or []
    if not choices:
        raise ModelConnectionError("模型服务没有返回回答")
    return str((choices[0].get("message") or {}).get("content") or "").strip()


def test_model_connection(connection: ModelConnection) -> dict:
    started = time.monotonic()
    reply = chat_completion(connection, [{"role": "user", "content": "只回复 OK"}], max_tokens=8)
    return {
        "ok": True,
        "provider": connection.provider,
        "model": connection.model,
        "latency_ms": round((time.monotonic() - started) * 1000),
        "message": "连接成功" if reply else "服务已响应",
    }
