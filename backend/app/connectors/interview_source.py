from __future__ import annotations

from app.connectors.url import UrlConnector


class InterviewSourceConnector(UrlConnector):
    name = "interview_source_url"
    source_type = "forum_interview"
    risk_level = "cautious"
