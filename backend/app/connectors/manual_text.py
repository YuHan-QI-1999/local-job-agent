from __future__ import annotations

from app.connectors.base import RawFetchResult, SourceConnector, SourceRef


class ManualTextConnector(SourceConnector):
    name = "manual_text"
    source_type = "manual_text"
    risk_level = "safe"

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        if not ref.raw_text:
            raise ValueError("manual_text connector requires raw_text")
        return RawFetchResult(
            title=ref.title,
            text=ref.raw_text,
            source_url=ref.url,
            source_type=self.source_type,
            item_type=str(ref.metadata.get("item_type", "user_note")),
            metadata=ref.metadata,
        )

