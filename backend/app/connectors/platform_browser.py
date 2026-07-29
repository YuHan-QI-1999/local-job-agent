from __future__ import annotations

from app.connectors.base import RawFetchResult, SourceConnector, SourceRef


class ReservedPlatformBrowserConnector(SourceConnector):
    source_type = "job_board"
    risk_level = "requires_local_browser_and_user_action"
    supported_modes = ("condition_form", "search_url", "current_page")

    async def fetch(self, ref: SourceRef) -> RawFetchResult:
        raise ValueError(
            f"{self.name} requires a local authorized browser operator. "
            "Pause for user login/CAPTCHA/risk-control action; never submit an application."
        )


class BossBrowserConnector(ReservedPlatformBrowserConnector):
    name = "boss_browser"


class LiepinBrowserConnector(ReservedPlatformBrowserConnector):
    name = "liepin_browser"


class ZhaopinBrowserConnector(ReservedPlatformBrowserConnector):
    name = "zhaopin_browser"

