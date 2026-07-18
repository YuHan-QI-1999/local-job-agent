from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

LOCAL_HASH_EMBEDDING_MODEL = "local-hash-v1"
LOCAL_HASH_DIMENSIONS = 128


class EmbeddingProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class EmbeddingRequestConfig:
    provider: str
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    timeout: float = 30


def tokenize_for_embedding(text: str) -> set[str]:
    tokens = set(re.findall(r"[A-Za-z0-9_#+.-]+|[\u4e00-\u9fff]{2,}", text.lower()))
    return {token for token in tokens if len(token.strip()) >= 2}


def embed_text(text: str, dimensions: int = LOCAL_HASH_DIMENSIONS) -> list[float]:
    vector = [0.0] * dimensions
    tokens = tokenize_for_embedding(text)
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def embed_text_with_config(text: str, config: EmbeddingRequestConfig) -> list[float]:
    if config.provider in {"none", "local_hash"}:
        return embed_text(text)
    if not config.model:
        raise EmbeddingProviderError("embedding model is required")
    if not config.base_url:
        raise EmbeddingProviderError(f"base_url is required for {config.provider} embeddings")
    if config.provider == "ollama":
        return request_ollama_embedding(text, config)
    if config.provider in {"openai_compatible", "lmstudio"}:
        return request_openai_compatible_embedding(text, config)
    raise EmbeddingProviderError(f"unsupported embedding provider: {config.provider}")


def request_ollama_embedding(text: str, config: EmbeddingRequestConfig) -> list[float]:
    payload = {"model": config.model, "prompt": text}
    response = post_json(join_url(config.base_url or "", "/api/embeddings"), payload, config)
    embedding = response.get("embedding")
    if embedding is None and isinstance(response.get("embeddings"), list) and response["embeddings"]:
        embedding = response["embeddings"][0]
    return normalize_remote_embedding(embedding, "Ollama")


def request_openai_compatible_embedding(text: str, config: EmbeddingRequestConfig) -> list[float]:
    payload = {"model": config.model, "input": text}
    response = post_json(join_url(config.base_url or "", "/v1/embeddings"), payload, config)
    data = response.get("data")
    if not isinstance(data, list) or not data:
        raise EmbeddingProviderError("OpenAI-compatible embedding response did not include data")
    return normalize_remote_embedding(data[0].get("embedding"), "OpenAI-compatible")


def post_json(url: str, payload: dict, config: EmbeddingRequestConfig) -> dict:
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise EmbeddingProviderError(f"embedding request failed for {url}: {exc}") from exc


def join_url(base_url: str, path: str) -> str:
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def normalize_remote_embedding(value: object, provider_name: str) -> list[float]:
    if not isinstance(value, list) or not value:
        raise EmbeddingProviderError(f"{provider_name} embedding response did not include a vector")
    try:
        vector = [float(item) for item in value]
    except (TypeError, ValueError) as exc:
        raise EmbeddingProviderError(f"{provider_name} embedding vector contains non-numeric values") from exc
    norm = math.sqrt(sum(item * item for item in vector))
    if norm == 0:
        return vector
    return [round(item / norm, 6) for item in vector]


def vector_to_json(vector: list[float]) -> str:
    return json.dumps(vector, separators=(",", ":"))


def vector_from_json(value: str) -> list[float]:
    return [float(item) for item in json.loads(value)]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True))
