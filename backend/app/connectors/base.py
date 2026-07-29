from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SearchQuery:
    keyword: str
    city: str | None = None
    page: int = 1
    filters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SourceRef:
    title: str
    url: str | None = None
    raw_text: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str | None
    source_type: str
    snippet: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RawFetchResult:
    title: str
    text: str
    source_url: str | None
    source_type: str
    item_type: str
    metadata: dict[str, Any] = field(default_factory=dict)
    raw_content: str | None = None
    raw_content_type: str | None = None


class SourceConnector(ABC):
    name: str
    source_type: str
    risk_level: str = "safe"

    async def search(self, query: SearchQuery) -> list[SearchResult]:
        return []

    @abstractmethod
    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        raise NotImplementedError


class ConnectorRegistry:
    def __init__(self) -> None:
        self._connectors: dict[str, SourceConnector] = {}

    def register(self, connector: SourceConnector) -> None:
        self._connectors[connector.name] = connector

    def get(self, name: str) -> SourceConnector:
        if name not in self._connectors:
            raise KeyError(name)
        return self._connectors[name]

    def list(self) -> list[SourceConnector]:
        return list(self._connectors.values())
