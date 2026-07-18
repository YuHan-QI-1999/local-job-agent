from __future__ import annotations

from app.connectors.base import RawFetchResult, SourceConnector, SourceRef


class TextFileConnector(SourceConnector):
    name = "text_file"
    source_type = "user_upload"
    risk_level = "safe"

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        if not ref.raw_text:
            raise ValueError("text_file connector requires raw_text")
        return RawFetchResult(
            title=ref.title,
            text=ref.raw_text,
            source_url=ref.url,
            source_type=self.source_type,
            item_type=str(ref.metadata.get("item_type", "user_note")),
            metadata=ref.metadata,
        )

