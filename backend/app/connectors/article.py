from __future__ import annotations

from app.connectors.base import RawFetchResult, SourceRef
from app.connectors.url import UrlConnector


class ArticleUrlConnector(UrlConnector):
    name = "article_url"
    source_type = "article"
    risk_level = "user_provided_public_article"

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        result = await super().fetch(ref)
        return RawFetchResult(
            title=result.title,
            source_url=result.source_url,
            text=result.text,
            source_type=self.source_type,
            item_type=ref.metadata.get("item_type", "user_note"),
            metadata={**result.metadata, "connector": self.name, "import_policy": "user_provided_url_only"},
            raw_content=result.raw_content,
            raw_content_type=result.raw_content_type,
        )
