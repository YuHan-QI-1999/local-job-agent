from app.connectors.base import ConnectorRegistry, SourceConnector
from app.connectors.article import ArticleUrlConnector
from app.connectors.company_career import CompanyCareerConnector
from app.connectors.documents import ImageOcrConnector, PdfFileConnector
from app.connectors.files import TextFileConnector
from app.connectors.interview_source import InterviewSourceConnector
from app.connectors.job_board import JobBoardConnector, JobBoardSearchConnector
from app.connectors.manual_text import ManualTextConnector
from app.connectors.url import UrlConnector
from app.connectors.web_job_search import WebJobSearchConnector
from app.connectors.platform_browser import BossBrowserConnector, LiepinBrowserConnector, ZhaopinBrowserConnector


def default_connector_registry() -> ConnectorRegistry:
    registry = ConnectorRegistry()
    registry.register(ManualTextConnector())
    registry.register(UrlConnector())
    registry.register(ArticleUrlConnector())
    registry.register(JobBoardConnector())
    registry.register(JobBoardSearchConnector())
    registry.register(InterviewSourceConnector())
    registry.register(CompanyCareerConnector())
    registry.register(WebJobSearchConnector())
    registry.register(BossBrowserConnector())
    registry.register(LiepinBrowserConnector())
    registry.register(ZhaopinBrowserConnector())
    registry.register(TextFileConnector())
    registry.register(PdfFileConnector())
    registry.register(ImageOcrConnector())
    return registry
