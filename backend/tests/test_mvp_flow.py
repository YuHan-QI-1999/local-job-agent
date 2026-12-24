from __future__ import annotations

import os
import asyncio
import shutil
import json
import threading
import pytest
from unittest.mock import AsyncMock
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TEST_DATA_DIR = Path("data/test-runtime")
os.environ.setdefault("LOCAL_JOB_AGENT_DATA_DIR", str(TEST_DATA_DIR))

from app.credibility.scoring import CredibilityInput, score_credibility
from app.credibility.service import ensure_default_profile, update_default_source_type_weights
from app.connectors import default_connector_registry
from app.connectors.base import RawFetchResult, SearchQuery, SearchResult, SourceRef
from app.connectors.company_career import (
    CompanyCareerConnector,
    allowed_company_url,
    dynamic_record_url,
    dynamic_record_fit_score,
    enrich_dynamic_records_from_html,
    extract_dynamic_job_records,
    extract_links,
    extract_structured_job_links,
    preferred_search_urls,
    _rank_official_results,
)
from app.connectors.documents import document_connector_status, extract_document_text, fetch_extracted_document
from app.connectors.url import html_to_text
from app.api.routes.connectors import list_connectors as list_connector_api
from app.db.session import get_connection
from app.db.init_db import init_db
from app.evidence.service import delete_evidence, get_evidence_item, get_evidence_text, import_fetch_result, import_text_evidence, list_evidence, update_evidence_credibility
from app.evidence.structured_import import import_structured_evidence_file
from app.applications.service import apply_resume_optimization, create_application, create_application_event, generate_application_materials, generate_browser_assist, generate_resume_export, generate_resume_optimization, list_application_events, update_application, update_application_event
from app.interview.service import create_interview_report_from_evidence, list_interview_reports
from app.jobs.service import clear_all_jobs, list_job_versions, list_jobs, parse_evidence_as_job, update_job_review_status
from app.jobs.recommendations import list_recommendations
from app.jobs.parser import parse_job_text
from app.matching.service import analyze_match
from app.memory.service import list_memory_items, update_memory_item, upsert_memory_item
from app.preparation.service import create_preparation_report
from app.schemas.applications import ApplicationCreateRequest, ApplicationEventCreateRequest, ApplicationEventUpdateRequest, ApplicationUpdateRequest, ResumeOptimizationApplyRequest
from app.rag.answer import evidence_search_answer
from app.rag.settings import ensure_default_rag_settings, rebuild_default_rag_index, update_rag_settings
from app.resumes.service import analyze_resume, delete_resume, get_resume, get_resume_version_diff, import_resume, list_resume_facts, list_resume_versions, upsert_resume_fact
from app.schemas.evidence import TextImportRequest
from app.schemas.model_settings import ModelSettingsUpdate
from app.schemas.memory import MemoryUpdateRequest, MemoryUpsertRequest
from app.schemas.rag import RagSettingsUpdate
from app.schemas.resumes import ResumeFactUpsertRequest, ResumeImportRequest
from app.schemas.tasks import CompanyCareerTaskRequest, JobBoardSearchTaskRequest, UrlBatchTaskRequest
from app.settings.model_settings import ensure_default_model_settings, update_default_model_settings
from app.tasks.service import create_article_url_batch_task, create_company_career_task, create_interview_source_batch_task, create_job_board_batch_task, create_job_board_search_task, create_url_batch_task, get_task, recover_unfinished_tasks, rerun_task, run_url_batch_task
from app.tasks.worker import run_worker_once
from app.schemas.search_agent import CompanyDiscoveryRequest, DailySearchRunCreateRequest, DirectionSuggestionRequest, JobSearchTargetUpsert, SearchIntentRequest, SearchPlanCreateRequest, TargetCompanyUpsert
from app.schemas.automation import AutomationPolicyUpsert
from app.automation.service import run_due_automation_once, upsert_policy
from app.search_agent.service import create_daily_search_run, create_plan, discover_companies, execute_daily_search_run, execute_plan, get_daily_search_run, get_plan, list_action_inbox, list_career_sites, list_companies, preview_search_terms, suggest_directions, upsert_company, upsert_target
from app.search_agent.service import _aggregate_plan_status, _existing_job_is_reusable, _looks_like_job_search_result
from app.search_agent.intent import analyze_search_intent
from app.tasks.repository import SearchTaskRepository
from app.connectors.http_safety import validate_public_http_url
from app.connectors.web_job_search import WebJobSearchConnector
from app.browser.service import (
    authenticate_browser,
    capture_job,
    claim_next_task,
    complete_task,
    create_browser_task,
    create_pairing,
    disconnect_pairing,
    get_pairing_status,
    heartbeat_task,
    list_browser_tasks,
    pause_task,
    resume_task,
)
from app.schemas.browser import BrowserCaptureRequest, BrowserTaskCreateRequest
from app.llm import client as llm_client
from app.llm import secrets as llm_secrets
from app.llm.client import ModelConnection
from app.llm.providers import list_provider_presets
from app.target_jobs.service import (
    analyze_target_job,
    build_interview_queries,
    create_interview_search,
    create_target_campaign,
    create_target_job,
    get_workspace,
    prepare_target_job,
    create_debrief,
    generate_practice_plan,
    list_debriefs,
    list_practice_items,
    update_practice_item,
)
from app.schemas.target_jobs import InterviewDebriefCreateRequest, PracticeItemUpdateRequest


def test_job_parser_recognizes_mainland_brand_company_name() -> None:
    parsed = parse_job_text("字节跳动 大模型应用开发工程师\n北京\n岗位要求：Python、LLM、RAG")

    assert parsed.company_name_raw == "字节跳动"
    assert build_interview_queries("字节跳动", "字节跳动 大模型应用开发工程师")[0] == "字节跳动 大模型应用开发工程师 面经"


def test_candidate_job_review_status_persists_and_target_shortlists() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(TextImportRequest(
        title="候选岗位", text="字节跳动 后端开发工程师\n北京\n岗位要求：Python Redis",
        source_type="manual_text", item_type="job_post",
    ))
    job = parse_evidence_as_job(evidence.id)

    assert job.review_status == "inbox"
    assert update_job_review_status(job.id, "ignored").review_status == "ignored"
    create_target_job(job.id, None, "considering", 0, None)
    assert list_jobs(review_status="shortlisted")[0].id == job.id


def test_company_list_counts_all_official_jobs_and_campus_host_aliases() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="腾讯目标", roles=["后端开发"]))
    upsert_company(TargetCompanyUpsert(
        target_id=target.id, name="腾讯", aliases=["腾讯科技"],
        career_url="https://careers.tencent.com/zh-cn/", discovery_status="verified", career_access="public",
    ))
    campus_job = import_text_evidence(TextImportRequest(
        title="腾讯 后端开发工程师", text="腾讯科技 后端开发工程师\n上海\n岗位要求：Python",
        source_url="https://join.qq.com/post/123", source_type="company_career", item_type="job_post",
    ))
    parse_evidence_as_job(campus_job.id)
    non_official_job = import_text_evidence(TextImportRequest(
        title="腾讯 后端开发工程师", text="腾讯科技 后端开发工程师\n上海\n岗位要求：Python",
        source_url="https://www.zhipin.com/job_detail/456", source_type="job_board", item_type="job_post",
    ))
    parse_evidence_as_job(non_official_job.id)

    company = list_companies(target.id)[0]

    assert company.stored_job_count == 1


def test_domestic_career_site_catalog_separates_candidates_from_verified_sites() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    all_sites = list_career_sites()
    verified = list_career_sites("verified")
    candidates = list_career_sites("candidate")

    from app.search_agent.career_site_catalog import VERIFIED_CAREER_SITES
    assert {site.company_name for site in verified} == set(VERIFIED_CAREER_SITES)
    assert len(candidates) >= 40
    assert len(all_sites) == len(verified) + len(candidates)
    assert next(item for item in verified if item.company_name == "蚂蚁集团").supports_detail is True
    assert next(item for item in verified if item.company_name == "阅文集团").supports_detail is True
    oppo = next(item for item in candidates if item.company_name == "OPPO")
    assert oppo.supports_detail is False
    assert oppo.source_name == "Campus2026"
    assert oppo.source_url == "https://github.com/namewyf/Campus2026"
    assert next(item for item in candidates if item.company_name == "宇树科技").source_name == "Xbotics具身智能招聘汇总"


def test_promoted_domestic_catalog_site_becomes_available_to_company_discovery() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE career_site_registry SET status='verified', supports_detail=1 WHERE company_name='阿里巴巴'"
        )
        conn.commit()
    finally:
        conn.close()
    target = upsert_target(JobSearchTargetUpsert(
        name="阿里目标", roles=["软件开发"], company_preferences=["阿里巴巴"], company_sizes=["互联网大厂"],
    ))

    result = discover_companies(CompanyDiscoveryRequest(
        target_id=target.id, max_companies=1, jobs_per_company=2, execute_immediately=False,
    ))

    assert result.companies[0].name == "阿里巴巴"
    assert result.companies[0].career_url == "https://talent.alibaba.com/"
    assert result.companies[0].discovery_status == "verified"
    assert get_plan(result.plan_id).steps[0].connector_id == "company_career"


def test_user_controls_direction_and_resume_suggestions_stay_optional() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    resume = import_resume(ResumeImportRequest(
        name="LLM 后端简历",
        text="使用 Python FastAPI 开发大模型应用，完成 RAG、Agent、Redis 和 MySQL 项目。",
    ))
    target = upsert_target(JobSearchTargetUpsert(
        name="大模型应用方向",
        roles=["大模型应用开发"],
        cities=["上海"],
        role_aliases=["LLM 应用工程师"],
        locked_keywords=["Python", "RAG"],
        suggested_keywords=["Agent"],
        exclude_keywords=["外包"],
        search_mode="balanced",
    ))
    suggestions = suggest_directions(DirectionSuggestionRequest(resume_id=resume.id, target_id=target.id))

    assert target.roles == ["大模型应用开发"]
    assert target.role_aliases == ["LLM 应用工程师"]
    assert target.locked_keywords == ["Python", "RAG"]
    assert target.search_mode == "balanced"
    assert any(item.source == "resume" for item in suggestions.items)
    assert all(item.value not in target.roles for item in suggestions.items)


def test_resume_analysis_builds_reviewable_facts_and_direction_candidates() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    resume = import_resume(ResumeImportRequest(
        name="后端测试简历",
        text="""本科，使用 Python、FastAPI、Redis 和 MySQL。
工作经历
星河科技有限公司｜后端实习生｜2024.06-2024.09
- 负责使用 FastAPI 开发后端接口
- 优化 Redis 缓存并参与 MySQL 数据表设计
项目经历
校园问答项目｜2024.10-2025.01
- 完成 RAG 检索流程搭建
- 设计问题召回效果评测""",
    ))
    repeated = import_resume(ResumeImportRequest(
        name="后端测试简历",
        text=resume.raw_text,
    ))

    analysis = analyze_resume(resume.id)

    assert repeated.id == resume.id
    assert analysis.ai_enhanced is False
    assert analysis.analysis_reason == "remote_resume_permission_not_granted"
    assert "Python" in analysis.skills
    assert "本科" in analysis.education
    assert "后端开发" in analysis.direction_candidates
    assert "大模型应用开发" in analysis.direction_candidates
    assert len(analysis.experience_groups) == 2
    assert analysis.experience_groups[0].title.startswith("星河科技有限公司")
    assert len(analysis.experience_groups[0].highlights) == 2
    assert len([item for item in analysis.resume.facts if item.fact_type == "experience" and item.status == "inferred"]) == 2
    assert any(item.fact_type == "skill" and item.value == "Python" and item.status == "inferred" for item in analysis.resume.facts)
    assert any(item.fact_type == "education" and item.value == "本科" and item.status == "inferred" for item in analysis.resume.facts)


def test_company_discovery_builds_direction_scoped_company_table_and_five_job_steps() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="互联网中厂后端",
        preference_text="想去上海或杭州的互联网中厂，做 Java 后端开发",
        company_preferences=["互联网中厂", "小红书"],
        roles=["Java 后端开发"], cities=["上海", "杭州"], industries=["互联网"],
        company_sizes=["1000-9999人"], locked_keywords=["Java", "Spring Boot"],
    ))

    result = discover_companies(CompanyDiscoveryRequest(
        target_id=target.id, max_companies=6, jobs_per_company=5,
        search_base_url="http://127.0.0.1:8080", execute_immediately=False,
    ))

    assert len(result.companies) == 6
    assert all(company.target_id == target.id for company in result.companies)
    assert target.company_preferences == ["互联网中厂", "小红书"]
    assert result.companies[0].name == "小红书"
    assert result.companies[0].fit_reason
    assert result.companies[0].career_url == "https://job.xiaohongshu.com/"
    assert result.companies[0].discovery_status == "verified"
    assert result.companies[0].career_url_source == "catalog"
    assert all(company.career_url or company.official_url for company in result.companies)
    website_only = [company for company in result.companies if not company.career_url]
    assert website_only
    assert all(company.official_url for company in website_only)
    assert all(company.discovery_status == "suggested" for company in website_only)
    assert list_companies(target.id)[0].fit_score >= list_companies(target.id)[-1].fit_score
    plan = get_plan(result.plan_id)
    assert len(plan.steps) == len([company for company in result.companies if company.career_url])
    assert all(step.query["company_id"] not in {company.id for company in website_only} for step in plan.steps)
    assert all(step.connector_id == "company_career" for step in plan.steps)
    assert all(not step.requires_user_action for step in plan.steps)
    assert all(step.query.get("max_jobs_per_company", step.query.get("max_results")) == 5 for step in plan.steps)
    assert all(step.query["company_id"] for step in plan.steps)


def test_known_career_catalog_repairs_old_failed_company_rows() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="互联网大厂", roles=["后端开发"]))
    company = upsert_company(TargetCompanyUpsert(
        target_id=target.id, name="腾讯", discovery_status="failed",
        last_error="<urlopen error [Errno 61] Connection refused>",
    ))

    repaired = list_companies(target.id)[0]

    assert repaired.id == company.id
    assert repaired.career_url == "https://careers.tencent.com/zh-cn/"
    assert repaired.discovery_status == "verified"
    assert repaired.career_access == "public"
    assert repaired.career_url_source == "catalog"
    assert repaired.last_error is None


def test_public_search_falls_back_when_local_searxng_is_not_running(monkeypatch) -> None:
    connector = WebJobSearchConnector()

    def unavailable_local(*args, **kwargs):
        raise OSError("connection refused")

    def public_fallback(query: str, max_results: int, sites=None):
        return [SearchResult(
            title="Acme Careers", url="https://careers.example.com/jobs/backend",
            source_type="job_board", metadata={"engine": "public_fallback"},
        )]

    monkeypatch.setattr(connector, "request_search", unavailable_local)
    monkeypatch.setattr(connector, "request_public_search", public_fallback)

    results = asyncio.run(connector.search(SearchQuery(
        keyword="Acme backend careers", filters={"search_base_url": "http://127.0.0.1:8080"},
    )))

    assert results[0].url == "https://careers.example.com/jobs/backend"
    assert results[0].metadata["engine"] == "public_fallback"


def test_public_job_search_rejects_articles_and_keeps_matching_job_pages() -> None:
    query = {"role": "后端开发工程师", "company": None}
    article = SearchResult(
        title="AI（人工知能）とは？", url="https://example.com/ai-guide",
        source_type="job_board", snippet="AI 基础知识与行业趋势",
    )
    job = SearchResult(
        title="后端开发工程师招聘", url="https://careers.example.com/jobs/123",
        source_type="job_board", snippet="负责服务端系统开发",
    )

    assert _looks_like_job_search_result(article, query) is False
    assert _looks_like_job_search_result(job, query) is True


def test_career_landing_page_is_not_treated_as_a_job_detail() -> None:
    assert CompanyCareerConnector is not None
    from app.connectors.company_career import looks_like_job_link

    assert looks_like_job_link("https://example.com/careers", "公司招聘", ["后端开发"]) is False
    assert looks_like_job_link("https://example.com/jobs/123", "Java 工程师", ["后端开发"]) is True


def test_company_career_uses_tencent_official_job_api(monkeypatch) -> None:
    connector = CompanyCareerConnector()

    def official_json(url: str, **kwargs):
        if "/Query?" in url:
            return {"Code": 200, "Data": {"Posts": [
                {"PostId": "123", "RecruitPostName": "腾讯云后端开发工程师", "Responsibility": "负责服务端研发"},
                {"PostId": "999", "RecruitPostName": "高级技术美术", "Responsibility": "负责工具开发"},
            ]}}
        return {"Code": 200, "Data": {
            "RecruitPostName": "腾讯云后端开发工程师", "LocationName": "深圳",
            "RequireWorkYearsName": "两年以上工作经验", "Responsibility": "负责服务端研发",
            "Requirement": "熟悉 Python 和 Go",
        }}

    monkeypatch.setattr(connector, "request_json", official_json)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://careers.tencent.com/zh-cn/"],
            "keywords": ["后端开发"], "max_results": 5,
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert len(results) == 1
    assert results[0].url == "https://careers.tencent.com/zh-cn/jobdesc.html?postId=123"
    assert "公司：腾讯" in fetched.text
    assert "熟悉 Python 和 Go" in fetched.text


def test_company_career_uses_tencent_campus_api_with_structured_city(monkeypatch) -> None:
    connector = CompanyCareerConnector()

    def official_json(url: str, **kwargs):
        if url.endswith("/position/searchPosition"):
            assert kwargs["body"]["keyword"] == "后端开发"
            return {"status": 0, "data": {"positionList": [{
                "postId": "1210646470286783488", "positionTitle": "后台开发",
                "workCities": "深圳总部 北京 上海", "projectName": "日常实习",
                "recruitLabelName": "日常实习", "bgs": "CSIG IEG",
            }]}}
        assert "getJobDetailsByPostId" in url
        return {"status": 0, "data": {
            "postId": "1210646470286783488", "title": "后台开发",
            "workCityList": ["深圳总部", "北京", "上海"],
            "desc": "负责实现和优化产品功能以及关键服务。",
            "request": "熟练掌握 Java、Go 等一门开发语言。",
        }}

    monkeypatch.setattr(connector, "request_json", official_json)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://careers.tencent.com/zh-cn/"],
            "keywords": ["后端开发"], "roles": ["后端开发"], "cities": ["上海"],
            "candidate_types": ["校招", "实习"], "max_results": 5,
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert results[0].url == (
        "https://join.qq.com/jobdesc.html?postId=1210646470286783488&recruitType=%E6%97%A5%E5%B8%B8%E5%AE%9E%E4%B9%A0"
    )
    assert "工作地点：深圳总部、北京、上海" in fetched.text
    assert "招聘类型：日常实习" in fetched.text


def test_company_career_uses_meituan_official_job_api(monkeypatch) -> None:
    connector = CompanyCareerConnector()

    def official_json(url: str, **kwargs):
        if url.endswith("getJobList"):
            return {"data": {"list": [{
                "jobUnionId": "456", "name": "后端开发工程师", "jobDuty": "负责平台研发",
            }]}}
        return {"data": {
            "name": "后端开发工程师", "cityList": [{"name": "北京"}], "workYear": "3年",
            "jobDuty": "负责平台研发", "jobRequirement": "熟悉 Java 和分布式系统",
        }}

    monkeypatch.setattr(connector, "request_json", official_json)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://zhaopin.meituan.com/"],
            "keywords": ["后端开发"], "max_results": 5,
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert len(results) == 1
    assert results[0].url == "https://zhaopin.meituan.com/web/position/detail?jobUnionId=456"
    assert "公司：美团" in fetched.text
    assert "熟悉 Java 和分布式系统" in fetched.text


def test_company_career_uses_yuewen_company_job_api(monkeypatch) -> None:
    connector = CompanyCareerConnector()

    def official_json(url: str, **kwargs):
        assert url == "https://joinapi.yuewen.com/getJobList"
        return {"code": "0", "data": [{
            "jobTitle": "全栈开发工程师", "workLocationName": "上海市",
            "duty": ["负责海外业务平台全栈开发和 Agent 开发"],
            "require": ["精通 Core Java 或 Golang，熟悉 Node.js"],
            "applyUrl": "http://yuewen.zhiye.com/form?fromPage=job&jobAdId=abc-123",
        }]}

    monkeypatch.setattr(connector, "request_json", official_json)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://join.yuewen.com/social"],
            "roles": ["后端开发"], "keywords": ["Java"], "max_results": 5,
            "candidate_types": ["社招"],
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert len(results) == 1
    assert results[0].url == "https://yuewen.zhiye.com/form?fromPage=job&jobAdId=abc-123"
    assert "公司：阅文集团" in fetched.text
    assert "精通 Core Java 或 Golang" in fetched.text


def test_company_career_uses_antgroup_official_job_api(monkeypatch) -> None:
    connector = CompanyCareerConnector()

    def official_json(url: str, **kwargs):
        if url.endswith("/search"):
            assert kwargs["body"]["key"] == "后端开发"
            return {"success": True, "content": [{
                "id": 25073005972803, "name": "蚂蚁集团-数据工程师-后端开发",
                "description": "负责具身智能数据平台后端开发",
                "requirement": "熟悉 Java 和分布式系统",
            }]}
        assert url.endswith("/detail")
        return {"success": True, "content": {
            "id": 25073005972803, "name": "蚂蚁集团-数据工程师-后端开发",
            "workLocations": ["上海"], "experience": {"from": 5},
            "description": "负责具身智能数据平台后端开发",
            "requirement": "熟悉 Java 和分布式系统",
        }}

    monkeypatch.setattr(connector, "request_json", official_json)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://talent.antgroup.com/"],
            "keywords": ["后端开发"], "max_results": 5,
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert len(results) == 1
    assert results[0].url.endswith("positionId=25073005972803")
    assert "公司：蚂蚁集团" in fetched.text
    assert "熟悉 Java 和分布式系统" in fetched.text


def test_company_career_uses_vivo_official_job_api(monkeypatch) -> None:
    connector = CompanyCareerConnector()

    def official_json(url: str, **kwargs):
        if url.endswith("/page"):
            assert kwargs["body"]["keyword"] == "后端开发"
            return {"code": 0, "data": [{
                "job_id": "M123", "job_title": "后端开发工程师",
                "job_desc": "岗位职责：负责服务平台开发。\n任职要求：熟悉 Java 和分布式系统。",
            }]}
        return {"code": 0, "data": {
            "job_id": "M123", "job_title": "后端开发工程师", "yoe_min": 3,
            "job_location_list": [{"city": "深圳"}],
            "job_desc": "岗位职责：负责服务平台开发。\n任职要求：熟悉 Java 和分布式系统。",
        }}

    monkeypatch.setattr(connector, "request_json", official_json)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://career.vivo.com/jobs"],
            "keywords": ["后端开发"], "max_results": 5,
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert results[0].url == "https://career.vivo.com/job-detail?_irjid=M123"
    assert "公司：vivo" in fetched.text
    assert "任职要求：\n熟悉 Java 和分布式系统" in fetched.text


def test_company_career_uses_baidu_official_server_data(monkeypatch) -> None:
    connector = CompanyCareerConnector()
    list_payload = {
        "listData": {"listDetailData": [{
            "postId": "baidu-123", "name": "后端开发工程师",
            "workContent": "负责服务端研发", "serviceCondition": "熟悉 Go",
        }, {
            "postId": "baidu-product", "name": "后端产品经理",
            "workContent": "负责产品规划", "serviceCondition": "产品经验",
        }]},
    }
    detail_payload = {
        "detailData": {"postInfo": {
            "postId": "baidu-123", "name": "后端开发工程师", "workPlace": "北京市",
            "workYears": "3年以上", "workContent": "负责服务端研发", "serviceCondition": "熟悉 Go",
        }},
    }

    def official_html(url: str) -> str:
        payload = detail_payload if "/detail/" in url else list_payload
        return f"<script>window.__INITIAL_DATA__ ={json.dumps(payload, ensure_ascii=False)}; window.prefix='/jobs'</script>"

    monkeypatch.setattr(connector, "fetch_html", official_html)
    results = asyncio.run(connector.search(SearchQuery(
        keyword="后端开发", filters={
            "start_urls": ["https://talent.baidu.com/jobs/social"],
            "roles": ["后端开发"], "keywords": ["后端开发"],
            "candidate_types": ["社招"], "max_results": 20,
        },
    )))
    fetched = asyncio.run(connector.fetch(SourceRef(title=results[0].title, url=results[0].url)))

    assert len(results) == 1
    assert results[0].url == "https://talent.baidu.com/jobs/detail/SOCIAL/baidu-123"
    assert "公司：百度" in fetched.text
    assert "熟悉 Go" in fetched.text


def test_daily_search_plan_includes_enabled_target_companies() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="官网日搜", roles=["后端开发"]))
    upsert_company(TargetCompanyUpsert(
        target_id=target.id, name="百度", career_url="https://talent.baidu.com/jobs/social",
        discovery_status="verified", career_access="public", career_url_source="catalog",
    ))

    run = create_daily_search_run(DailySearchRunCreateRequest(
        target_id=target.id, include_public_search=False,
    ))
    plan = get_plan(run.plan_id)

    company_steps = [step for step in plan.steps if step.connector_id == "company_career"]
    assert len(company_steps) == 1
    assert company_steps[0].query["max_results"] == 100
    assert company_steps[0].query["collection_mode"] == "filtered_catalog"
    assert company_steps[0].query["collection_keywords"] == ["开发", "研发", "工程师", "技术"]
    assert company_steps[0].query["refresh_existing"] is False


def test_daily_company_check_reuses_existing_job_without_refetching_detail(monkeypatch) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="增量官网检查", roles=["后端开发"], cities=["上海"]))
    upsert_company(TargetCompanyUpsert(
        target_id=target.id, name="百度", career_url="https://talent.baidu.com/jobs/social",
        discovery_status="verified", career_access="public", career_url_source="catalog",
    ))
    source_url = "https://talent.baidu.com/jobs/detail/GRADUATE/existing"
    job = parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="上海后端开发工程师", text="百度 上海后端开发工程师\n上海\n校园招聘\n负责后端开发与服务稳定性建设。",
        source_url=source_url, source_type="company_career", item_type="job_post",
    )).id)

    async def fake_search(self, query):
        return [SearchResult(
            title="上海后端开发工程师", url=source_url,
            source_type="company_career", snippet="上海 校园招聘",
        )]

    async def unexpected_fetch(self, ref):
        raise AssertionError("an unchanged official URL must not refetch its JD during a daily check")

    monkeypatch.setattr(CompanyCareerConnector, "search", fake_search)
    monkeypatch.setattr(CompanyCareerConnector, "fetch", unexpected_fetch)
    run = create_daily_search_run(DailySearchRunCreateRequest(
        target_id=target.id, include_public_search=False,
    ))
    execute_daily_search_run(run.id)
    step = get_plan(run.plan_id).steps[0]
    refreshed_job = next(item for item in list_jobs() if item.id == job.id)

    assert step.status == "completed"
    assert step.task_id is None
    assert step.result_count == 1
    assert refreshed_job.last_seen_at >= job.last_seen_at


def test_incremental_check_refreshes_incomplete_legacy_job_rows() -> None:
    query = {"cities": ["上海"], "candidate_types": ["校招", "实习"]}

    assert _existing_job_is_reusable({
        "source_url": "https://jobs.example.com/campus/1", "city": "上海",
        "job_type": "实习", "experience": None, "description": "后端开发实习生",
    }, query) is True
    assert _existing_job_is_reusable({
        "source_url": "https://jobs.example.com/campus/2", "city": None,
        "job_type": "实习", "experience": "2026年", "description": "后端开发实习生",
    }, query) is False


def test_deleting_one_of_two_resumes_with_shared_source_keeps_the_other_readable() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    shared_text = "Python backend engineer with Redis experience."
    first = import_resume(ResumeImportRequest(name="共享原文 A", text=shared_text))
    second = import_resume(ResumeImportRequest(name="共享原文 B", text=shared_text))
    conn = get_connection()
    try:
        artifact_rows = conn.execute("SELECT id, raw_text_path FROM raw_artifacts WHERE id IN (SELECT artifact_id FROM resumes WHERE id IN (?, ?))", (first.id, second.id)).fetchall()
        assert len(artifact_rows) == 1
        shared_path = Path(artifact_rows[0]["raw_text_path"])
    finally:
        conn.close()

    first_delete = delete_resume(first.id)

    assert first_delete.removed_files == []
    assert get_resume(second.id).raw_text == shared_text
    assert shared_path.exists()

    second_delete = delete_resume(second.id)

    assert second_delete.removed_files
    assert not shared_path.exists()


def test_daily_search_run_wraps_internal_plan_and_keeps_search_terms_visible() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="Java 后端",
        roles=["Java 后端"],
        cities=["杭州"],
        role_aliases=["服务端开发"],
        locked_keywords=["Spring Boot"],
        suggested_keywords=["微服务"],
        search_mode="balanced",
    ))
    run = create_daily_search_run(DailySearchRunCreateRequest(
        target_id=target.id, platform_connectors=["boss_browser"], include_public_search=True,
    ))
    plan = get_plan(run.plan_id)
    public_queries = [step.query["keyword"] for step in plan.steps if step.mode == "public_search"]

    assert run.status == "running"
    assert len(public_queries) == 2
    assert any("Java 后端" in query and "Spring Boot" in query for query in public_queries)
    assert any("服务端开发" in query and "Spring Boot" in query for query in public_queries)
    assert all("微服务" not in query for query in public_queries)


def test_browser_task_completion_closes_daily_run_and_ready_task_is_actionable() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="浏览器值守", roles=["Python 后端"]))
    run = create_daily_search_run(DailySearchRunCreateRequest(
        target_id=target.id, platform_connectors=["boss_browser"], include_public_search=False,
    ))

    execute_daily_search_run(run.id)
    waiting = get_daily_search_run(run.id)
    ready_actions = [item for item in list_action_inbox() if item.kind == "browser_ready"]

    assert waiting.status == "waiting_user"
    assert waiting.finished_at is None
    assert len(ready_actions) == 1

    pairing = create_pairing("daily run extension", 7)
    pairing_id = authenticate_browser(pairing.token)
    task = claim_next_task(pairing_id)
    assert task is not None
    complete_task(task.id, pairing_id, "completed", "done")

    completed = get_daily_search_run(run.id)
    assert completed.status == "completed"
    assert completed.finished_at is not None
    assert "已完成" in completed.summary


def test_local_automation_runs_due_policy_and_schedules_the_next_day() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="本地值班", roles=["Python 后端"]))
    policy = upsert_policy(target.id, AutomationPolicyUpsert(
        enabled=True, run_time_local="09:30", timezone="Asia/Shanghai",
        include_public_search=False, include_platform_search=False,
    ))
    conn = get_connection()
    try:
        conn.execute("UPDATE automation_policies SET next_run_at=? WHERE id=?", ("2020-01-01T00:00:00+00:00", policy.id))
        conn.commit()
    finally:
        conn.close()

    results = run_due_automation_once(datetime.now(timezone.utc))

    assert len(results) == 1
    assert results[0].daily_run_id
    assert results[0].status == "completed"
    assert results[0].policy.last_run_at
    assert results[0].policy.next_run_at > results[0].policy.last_run_at


def test_interested_job_creates_prepared_campaign_automatically() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(TextImportRequest(
        title="Python 后端开发",
        text="示例科技 Python 后端开发\n上海\n岗位要求：Python FastAPI Redis MySQL",
        source_type="manual_text", item_type="job_post",
    ))
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(ResumeImportRequest(
        name="后端简历", text="Python 后端工程师，使用 FastAPI、Redis 和 MySQL 开发业务系统。",
    ))
    workspace = create_target_campaign(job.id, collect_interviews=False)

    assert workspace.target_job.resume_id == resume.id
    assert workspace.latest_match is not None
    assert workspace.latest_preparation is not None
    assert workspace.target_job.status == "preparing"
    assert workspace.readiness["completed_steps"] >= 3
    assert workspace.brief["fit_level"].startswith("初步匹配") or workspace.brief["fit_level"] == "需要谨慎判断"


def test_recommendations_explain_direction_freshness_duplicates_and_feedback() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="上海 Python 后端", roles=["Python 后端"], cities=["上海"],
        role_aliases=["服务端开发"], locked_keywords=["FastAPI"],
        exclude_keywords=["外包"], search_mode="balanced",
    ))
    first_evidence = import_text_evidence(TextImportRequest(
        title="岗位一", text="示例科技 Python 后端\n上海\n岗位要求：Python FastAPI Redis",
        source_url="https://example.com/jobs/one", source_type="manual_text", item_type="job_post",
    ))
    second_evidence = import_text_evidence(TextImportRequest(
        title="岗位二", text="示例科技 Python 后端\n上海\n岗位要求：Python FastAPI Redis",
        source_url="https://example.com/jobs/two", source_type="manual_text", item_type="job_post",
    ))
    first_job = parse_evidence_as_job(first_evidence.id)
    second_job = parse_evidence_as_job(second_evidence.id)
    update_job_review_status(first_job.id, "ignored", "薪资不符", target.id)

    result = list_recommendations(target.id)
    recommendation = next(item for item in result.items if item.job.id == second_job.id)

    assert any("核心岗位词" in reason for reason in recommendation.reasons)
    assert recommendation.freshness.status == "new"
    assert recommendation.duplicate.possible is True
    assert first_job.id in recommendation.duplicate.related_job_ids
    assert recommendation.relevance_level in {"strong", "possible"}
    assert result.learned_feedback_count == 1


def test_recommendations_respect_salary_education_and_experience_settings() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="可接受条件", roles=["Python 后端"], cities=["上海"],
        salary_min_k=20, salary_max_k=35, education="本科", experience="1-3年",
    ))
    fitting = import_text_evidence(TextImportRequest(
        title="条件符合", text="示例科技 Python 后端\n上海\n20-30K\n本科\n1-3年\n岗位要求：Python Redis",
        source_type="manual_text", item_type="job_post",
    ))
    conflicting = import_text_evidence(TextImportRequest(
        title="条件冲突", text="另一科技 Python 后端\n上海\n40-60K\n硕士\n5年以上\n岗位要求：Python Redis",
        source_type="manual_text", item_type="job_post",
    ))
    fitting_job = parse_evidence_as_job(fitting.id)
    conflicting_job = parse_evidence_as_job(conflicting.id)

    result = list_recommendations(target.id)
    fitting_item = next(item for item in result.items if item.job.id == fitting_job.id)

    assert any("薪资" in reason for reason in fitting_item.reasons)
    assert any("学历" in reason for reason in fitting_item.reasons)
    assert any("经验" in reason for reason in fitting_item.reasons)
    assert conflicting_job.id not in {item.job.id for item in result.items}


def test_recommendations_hard_filter_city_candidate_type_and_student_experience() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="上海校招实习", roles=["后端开发"], cities=["上海"],
        candidate_types=["校招", "实习"], experiences=["在校生", "应届生"],
    ))
    accepted = parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="后端开发实习生",
        text="示例科技 后端开发实习生\n上海\n面向在校生，负责后端服务开发，要求熟悉 Python、Redis 和 MySQL。",
        source_type="manual_text", item_type="job_post",
    )).id)
    social = parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="后端开发工程师",
        text="示例科技 后端开发工程师\n上海\n3年以上\n社会招聘岗位，负责后端服务开发，要求熟悉 Python、Redis 和 MySQL。",
        source_type="manual_text", item_type="job_post",
    )).id)
    wrong_city = parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="后端开发校招",
        text="示例科技 后端开发校招\n北京\n面向应届生，负责后端服务开发，要求熟悉 Python、Redis 和 MySQL。",
        source_type="manual_text", item_type="job_post",
    )).id)
    unknown_type = parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="后端开发工程师",
        text="示例科技 后端开发工程师\n上海\n负责后端服务开发，要求熟悉 Python、Redis 和 MySQL，参与系统稳定性建设。",
        source_type="manual_text", item_type="job_post",
    )).id)

    result = list_recommendations(target.id)

    assert [item.job.id for item in result.items] == [accepted.id]
    assert social.id not in {item.job.id for item in result.items}
    assert wrong_city.id not in {item.job.id for item in result.items}
    assert unknown_type.id not in {item.job.id for item in result.items}
    assert result.direction_matched_count == 4
    assert result.exclusion_counts == {
        "candidate_type_mismatch": 1,
        "city_mismatch": 1,
        "candidate_type_unverified": 1,
    }


def test_search_term_preview_respects_user_expansion_mode() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="可控搜索", roles=["Java 后端"], cities=["杭州"],
        role_aliases=["服务端开发"], locked_keywords=["Spring Boot"],
        suggested_keywords=["微服务"], exclude_keywords=["外包"], search_mode="strict",
    ))
    strict = preview_search_terms(target.id)
    upsert_target(JobSearchTargetUpsert(
        name=target.name, roles=target.roles, cities=target.cities,
        role_aliases=target.role_aliases, locked_keywords=target.locked_keywords,
        suggested_keywords=target.suggested_keywords, exclude_keywords=target.exclude_keywords,
        search_mode="explore",
    ), target.id)
    explore = preview_search_terms(target.id)

    assert strict.platform_queries == ["Java 后端 Spring Boot"]
    assert strict.queries == strict.platform_queries
    assert strict.public_queries == ["Java 后端 Spring Boot 杭州 招聘"]
    assert all("招聘" not in query for query in strict.platform_queries)
    assert all("服务端开发" not in query and "微服务" not in query for query in strict.platform_queries)
    assert any("服务端开发" in query for query in explore.platform_queries)
    assert all("微服务" in query for query in explore.platform_queries)


def test_evidence_job_resume_match_and_search_flow() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    ensure_default_profile()

    evidence = import_text_evidence(
        TextImportRequest(
            title="Java后端开发",
            text=(
                "Java后端开发\n"
                "岗位职责：负责服务端开发\n"
                "岗位要求：本科，3年以上，熟悉Java Spring Boot MySQL Redis Docker\n"
                "加分项：Kafka"
            ),
            source_url="https://example.com/jobs/java-backend",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="测试简历",
            text="本科，2年Java后端经验，使用Spring Boot和MySQL做过订单系统，了解Redis。",
        )
    )

    report = analyze_match(resume.id, job.id)
    search = evidence_search_answer("Redis MySQL", limit=3)
    report_search = evidence_search_answer("Match report interview_risks Kafka", limit=3)

    assert evidence.source_url == "https://example.com/jobs/java-backend"
    assert "Java" in job.skills
    assert report.total_score > 0
    assert report.evidence_item_id
    assert any("Docker" in gap or "Kafka" in gap for gap in report.skill_gaps)
    assert search["citations"]
    assert any(
        citation["source_url"] == "https://example.com/jobs/java-backend"
        for citation in search["citations"]
    )
    assert "Match report" in report_search["answer"]
    assert any(citation["evidence_item_id"] == report.evidence_item_id for citation in report_search["citations"])


def test_resume_facts_confirmed_and_denied_guard_matching() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Guarded JD",
            text="Backend Engineer\nRequirements: Python Redis Kafka",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Fact Resume",
            text="Backend engineer with Python API experience.",
        )
    )

    inferred_facts = list_resume_facts(resume.id, status="inferred")
    upsert_resume_fact(resume.id, ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user"))
    upsert_resume_fact(resume.id, ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"))
    report = analyze_match(resume.id, job.id)

    assert any(fact.value == "Python" for fact in inferred_facts)
    assert any("Redis" in item for item in report.matched_evidence)
    assert any("Kafka" in gap and "denied" in gap.lower() for gap in report.skill_gaps)
    assert any("Denied facts" in item for item in report.recommendations)


def test_resume_versions_track_import_and_fact_changes() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    resume = import_resume(
        ResumeImportRequest(
            name="Versioned Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    imported_versions = list_resume_versions(resume.id)
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user", note="cache project"),
    )

    versions = list_resume_versions(resume.id)

    assert len(imported_versions) >= 1
    assert imported_versions[-1].version_type == "imported"
    assert len(versions) == len(imported_versions) + 1
    assert versions[0].version_type == "fact_upsert"
    assert versions[0].summary == "confirmed skill: Redis"
    assert any(fact["value"] == "Redis" and fact["status"] == "confirmed" for fact in versions[0].facts)
    assert versions[0].raw_text_hash == imported_versions[-1].raw_text_hash


def test_resume_version_diff_tracks_fact_additions_and_status_changes() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    resume = import_resume(
        ResumeImportRequest(
            name="Diff Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user", note="cache project"),
    )
    versions_after_add = list_resume_versions(resume.id)
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="denied", source="user", note="user corrected this"),
    )
    versions_after_change = list_resume_versions(resume.id)

    explicit_diff = get_resume_version_diff(
        resume.id,
        from_version_id=versions_after_add[0].id,
        to_version_id=versions_after_change[0].id,
    )
    latest_diff = get_resume_version_diff(resume.id)

    assert explicit_diff.fact_change_counts["changed"] == 1
    assert explicit_diff.fact_changes[0].change_type == "changed"
    assert explicit_diff.fact_changes[0].fact_type == "skill"
    assert explicit_diff.fact_changes[0].value == "Redis"
    assert explicit_diff.fact_changes[0].before["status"] == "confirmed"
    assert explicit_diff.fact_changes[0].after["status"] == "denied"
    assert latest_diff.from_version_id == explicit_diff.from_version_id
    assert latest_diff.to_version_id == explicit_diff.to_version_id


def test_credibility_scoring_prefers_url_and_snapshot() -> None:
    score = score_credibility(
        CredibilityInput(source_type="official_site", has_url=True, has_snapshot=True)
    )
    weak_score = score_credibility(
        CredibilityInput(source_type="manual_text", has_url=False, has_snapshot=False)
    )
    assert score > weak_score


def test_user_can_update_default_credibility_weights() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    profile = update_default_source_type_weights({"manual_text": 0.33, "job_board": 0.81})

    assert profile["weights"]["source_type"]["manual_text"] == 0.33
    assert profile["weights"]["source_type"]["job_board"] == 0.81

    try:
        update_default_source_type_weights({"unknown_source": 0.5})
    except ValueError as exc:
        assert "Unknown source type" in str(exc)
    else:
        raise AssertionError("unknown source type should be rejected")


def test_cross_source_repetition_raises_base_credibility() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    import_text_evidence(
        TextImportRequest(
            title="Official backend JD",
            text="Backend Engineer requirements include Python FastAPI Redis MySQL",
            source_url="https://company.example/jobs/backend",
            source_type="official_site",
            item_type="job_post",
        )
    )
    repeated = import_text_evidence(
        TextImportRequest(
            title="Job board backend JD",
            text="Backend Engineer requirements include Python FastAPI Redis MySQL and Docker",
            source_url="https://jobs.example/backend",
            source_type="job_board",
            item_type="job_post",
        )
    )
    baseline = score_credibility(CredibilityInput(source_type="job_board", has_url=True, has_snapshot=True))

    assert repeated.credibility_base > baseline
    assert repeated.credibility_base <= 1


def test_user_can_override_single_evidence_credibility() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="面经证据",
            text="Redis MySQL 高频考点",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    updated = update_evidence_credibility(evidence.id, 0.92)
    search = evidence_search_answer("Redis", limit=1)

    assert evidence.credibility_effective == evidence.credibility_base
    assert updated.credibility_user == 0.92
    assert updated.credibility_effective == 0.92
    assert search["citations"][0]["credibility"] == 0.92

    inherited = update_evidence_credibility(evidence.id, None)
    assert inherited.credibility_user is None
    assert inherited.credibility_effective == inherited.credibility_base


def test_resume_facts_are_searchable_as_rag_chunks() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    resume = import_resume(
        ResumeImportRequest(
            name="RAG Fact Resume",
            text="Backend engineer with Python experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(
            fact_type="skill",
            value="Kafka",
            status="denied",
            source="user",
            note="User explicitly said they have not used Kafka.",
        ),
    )

    answer = evidence_search_answer("Kafka denied guardrail", limit=3)

    assert answer["citations"]
    assert "Resume fact" in answer["answer"]
    assert "do not claim" in answer["answer"]
    assert any(citation["title"] == "Resume: RAG Fact Resume" for citation in answer["citations"])


def test_evidence_and_job_list_filters_and_sorting() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    job_evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Backend JD",
            text="Acme Company Backend Engineer\nRequirements: Python FastAPI Redis",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    note_evidence = import_text_evidence(
        TextImportRequest(
            title="Interview note",
            text="Frontend interview note about React",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    update_evidence_credibility(note_evidence.id, 0.95)
    job = parse_evidence_as_job(job_evidence.id)

    job_posts = list_evidence(item_type="job_post", query="Backend")
    credible = list_evidence(min_credibility=0.9, sort="credibility_desc")
    python_jobs = list_jobs(skill="Python", company="Acme")
    frontend_jobs = list_jobs(skill="React")

    assert [item.id for item in job_posts] == [job_evidence.id]
    assert credible[0].id == note_evidence.id
    assert [item.id for item in python_jobs] == [job.id]
    assert frontend_jobs == []


def test_evidence_import_dedupes_exact_same_hash_type_and_source() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    first = import_text_evidence(
        TextImportRequest(
            title="Duplicate JD first",
            text="Same exact JD text with Redis",
            source_url="https://example.com/jobs/dup",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    second = import_text_evidence(
        TextImportRequest(
            title="Duplicate JD second",
            text="Same exact JD text with Redis",
            source_url="https://example.com/jobs/dup",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    note = import_text_evidence(
        TextImportRequest(
            title="Same text as note",
            text="Same exact JD text with Redis",
            source_url="https://example.com/jobs/dup",
            source_type="manual_text",
            item_type="user_note",
        )
    )
    conn = get_connection()
    try:
        artifact_count = conn.execute("SELECT COUNT(*) AS count FROM raw_artifacts").fetchone()["count"]
        evidence_count = conn.execute("SELECT COUNT(*) AS count FROM evidence_items").fetchone()["count"]
    finally:
        conn.close()

    assert second.id == first.id
    assert second.artifact_id == first.artifact_id
    assert note.id != first.id
    assert artifact_count == 2
    assert evidence_count == 2


def test_job_parse_dedupes_by_source_url_and_tracks_versions() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    first_evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Backend v1",
            text="Acme Company Backend Engineer\nRequirements: Python Redis",
            source_url="https://example.com/jobs/backend",
            source_type="official_site",
            item_type="job_post",
        )
    )
    first_job = parse_evidence_as_job(first_evidence.id)
    repeated_job = parse_evidence_as_job(first_evidence.id)
    second_evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Backend v2",
            text="Acme Company Backend Engineer\nRequirements: Python Redis Kafka",
            source_url="https://example.com/jobs/backend",
            source_type="official_site",
            item_type="job_post",
        )
    )

    updated_job = parse_evidence_as_job(second_evidence.id)
    versions = list_job_versions(updated_job.id)

    assert repeated_job.id == first_job.id
    assert updated_job.id == first_job.id
    assert updated_job.status == "updated"
    assert updated_job.evidence_item_id == second_evidence.id
    assert len(list_jobs()) == 1
    assert len(versions) == 2
    assert {version.evidence_item_id for version in versions} == {first_evidence.id, second_evidence.id}
    assert any("Kafka" in version.snapshot["skills"] for version in versions)


def test_connector_registry_and_html_text_extraction() -> None:
    registry = default_connector_registry()
    names = {connector.name for connector in registry.list()}
    text = html_to_text("<html><head><title>JD</title><script>bad()</script></head><body><h1>后端开发</h1><p>熟悉 Redis</p></body></html>")

    assert {"manual_text", "url", "article_url", "job_board_url", "job_board_search", "interview_source_url", "company_career", "text_file", "pdf_file", "image_ocr"} <= names
    assert "后端开发" in text
    assert "Redis" in text
    assert "bad()" not in text


def test_connector_status_reports_optional_document_dependencies() -> None:
    status_by_name = {item.name: item for item in list_connector_api().items}
    pdf_status = document_connector_status("pdf_file")
    image_status = document_connector_status("image_ocr")

    assert status_by_name["url"].available is True
    assert status_by_name["text_file"].available is True
    assert status_by_name["pdf_file"].requirements == ["pypdf or PyPDF2"]
    assert status_by_name["image_ocr"].requirements == ["Pillow", "pytesseract", "local Tesseract OCR binary"]
    assert isinstance(pdf_status["available"], bool)
    assert isinstance(image_status["available"], bool)
    assert pdf_status["details"]
    assert image_status["details"]


def test_job_board_batch_task_uses_cautious_connector(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    registry = default_connector_registry()
    connector = registry.get("job_board_url")

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Job board Backend Engineer\nRequirements: Python FastAPI Redis",
            source_url=ref.url,
            source_type=self.source_type,
            item_type="job_post",
            metadata={"risk_control": "user_provided_url_only"},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.JobBoardConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.JobBoardConnector.fetch = fake_fetch

    task = create_job_board_batch_task(
        UrlBatchTaskRequest(
            name="Job board URL import",
            urls=["https://jobs.example.test/123"],
            parse_as_job=True,
        )
    )
    evidence = list_evidence(limit=1)[0]

    assert connector.source_type == "job_board"
    assert connector.risk_level == "cautious"
    assert task.connector_ids == ["job_board_url"]
    assert task.status == "completed"
    assert task.parsed_job_count == 1
    assert evidence.source_url == "https://jobs.example.test/123"
    conn = get_connection()
    try:
        artifact = conn.execute("SELECT * FROM raw_artifacts WHERE id = ?", (evidence.artifact_id,)).fetchone()
        assert artifact["source_id"] == "source_job_board"
    finally:
        conn.close()


def test_interview_source_batch_task_imports_and_structures_interview_evidence(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    registry = default_connector_registry()
    connector = registry.get("interview_source_url")

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Acme Backend interview\nQ: Redis cache consistency?\nQ: MySQL index design?",
            source_url=ref.url,
            source_type=self.source_type,
            item_type="interview_exp",
            metadata={"risk_control": "user_provided_url_only"},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.InterviewSourceConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.InterviewSourceConnector.fetch = fake_fetch

    task = create_interview_source_batch_task(
        UrlBatchTaskRequest(
            name="Interview source URL import",
            urls=["https://forum.example.test/interview/redis"],
            parse_as_job=True,
        )
    )
    evidence = list_evidence(limit=1)[0]
    conn = get_connection()
    try:
        artifact = conn.execute("SELECT * FROM raw_artifacts WHERE id = ?", (evidence.artifact_id,)).fetchone()
        reports = conn.execute("SELECT * FROM interview_reports WHERE evidence_item_id = ?", (evidence.id,)).fetchall()
        assert artifact["source_id"] == "source_forum_interview"
        assert len(reports) == 1
    finally:
        conn.close()

    assert connector.source_type == "forum_interview"
    assert connector.risk_level == "cautious"
    assert task.connector_ids == ["interview_source_url"]
    assert task.status == "completed"
    assert task.imported_count == 1
    assert task.parsed_job_count == 0
    assert task.query["item_type"] == "interview_exp"
    assert task.query["parse_as_job"] is False
    assert evidence.source_url == "https://forum.example.test/interview/redis"


def test_article_url_batch_task_imports_user_provided_articles(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    registry = default_connector_registry()
    connector = registry.get("article_url")

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Recruiting article about Acme backend interview process and Redis written test.",
            source_url=ref.url,
            source_type=self.source_type,
            item_type="user_note",
            metadata={"connector": self.name, "import_policy": "user_provided_url_only"},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.ArticleUrlConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.ArticleUrlConnector.fetch = fake_fetch

    task = create_article_url_batch_task(
        UrlBatchTaskRequest(
            name="Article URL import",
            urls=["https://mp.weixin.qq.com/s/example"],
            parse_as_job=True,
        )
    )
    evidence = list_evidence(limit=1)[0]

    assert connector.source_type == "article"
    assert connector.risk_level == "user_provided_public_article"
    assert task.connector_ids == ["article_url"]
    assert task.status == "completed"
    assert task.imported_count == 1
    assert task.parsed_job_count == 0
    assert task.query["item_type"] == "user_note"
    assert task.query["parse_as_job"] is False
    assert evidence.item_type == "user_note"
    assert evidence.source_url == "https://mp.weixin.qq.com/s/example"


def test_url_batch_task_imports_and_parses_jobs(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="后端开发\n岗位要求：本科 熟悉 Python FastAPI PostgreSQL",
            source_url=ref.url,
            source_type="web_page",
            item_type="job_post",
            metadata={},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.UrlConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.UrlConnector.fetch = fake_fetch

    task = create_url_batch_task(
        UrlBatchTaskRequest(
            name="测试 URL 批量导入",
            urls=["https://example.com/a", "https://example.com/a", "https://example.com/b"],
            parse_as_job=True,
        )
    )

    assert task.found_count == 2
    assert task.imported_count == 2
    assert task.parsed_job_count == 2
    assert task.status == "completed"
    assert all(item.job_post_id for item in task.items)


def test_url_batch_task_can_be_created_pending_then_run(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Backend Engineer\nRequirements: Python FastAPI Redis",
            source_url=ref.url,
            source_type="web_page",
            item_type="job_post",
            metadata={},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.UrlConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.UrlConnector.fetch = fake_fetch

    task = create_url_batch_task(
        UrlBatchTaskRequest(
            name="Pending URL task",
            urls=["https://example.com/jobs/backend"],
            parse_as_job=True,
        ),
        auto_run=False,
    )

    assert task.status == "pending"
    assert task.imported_count == 0

    run_url_batch_task(task.id)
    updated = get_task(task.id)
    assert updated.status == "completed"
    assert updated.imported_count == 1
    assert updated.parsed_job_count == 1


def test_rerun_task_retries_only_unfinished_items(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    calls: dict[str, int] = {}

    async def flaky_fetch(self, ref):
        calls[ref.url] = calls.get(ref.url, 0) + 1
        if ref.url.endswith("/b") and calls[ref.url] == 1:
            raise ValueError("temporary failure")
        return RawFetchResult(
            title=ref.title,
            text="Backend Engineer\nRequirements: Python Redis",
            source_url=ref.url,
            source_type="web_page",
            item_type="job_post",
            metadata={},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.UrlConnector.fetch", flaky_fetch)
    else:
        from app.tasks import service

        service.UrlConnector.fetch = flaky_fetch

    task = create_url_batch_task(
        UrlBatchTaskRequest(
            name="Retry URL task",
            urls=["https://example.com/a", "https://example.com/b"],
            parse_as_job=True,
        )
    )
    rerun = rerun_task(task.id)

    assert task.status == "partial_failed"
    assert task.imported_count == 1
    assert rerun.status == "completed"
    assert rerun.imported_count == 2
    assert rerun.parsed_job_count == 2
    assert calls["https://example.com/a"] == 1
    assert calls["https://example.com/b"] == 2


def test_recover_unfinished_tasks_reruns_stale_running_items(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Backend Engineer\nRequirements: Python FastAPI Redis",
            source_url=ref.url,
            source_type="web_page",
            item_type="job_post",
            metadata={},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.UrlConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.UrlConnector.fetch = fake_fetch

    task = create_url_batch_task(
        UrlBatchTaskRequest(
            name="Stale running task",
            urls=["https://example.com/jobs/backend"],
            parse_as_job=True,
        ),
        auto_run=False,
    )
    conn = get_connection()
    try:
        conn.execute("UPDATE search_tasks SET status = 'running' WHERE id = ?", (task.id,))
        conn.commit()
    finally:
        conn.close()

    recovery = recover_unfinished_tasks(run_now=True)
    recovered = get_task(task.id)

    assert recovery.scheduled_count == 1
    assert recovery.items[0].task_id == task.id
    assert recovery.items[0].unfinished_count == 1
    assert recovered.status == "completed"
    assert recovered.imported_count == 1
    assert recovered.parsed_job_count == 1


def test_task_worker_once_recovers_unfinished_tasks(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Backend Engineer\nRequirements: Python Redis",
            source_url=ref.url,
            source_type="web_page",
            item_type="job_post",
            metadata={},
        )

    if monkeypatch is not None:
        monkeypatch.setattr("app.tasks.service.UrlConnector.fetch", fake_fetch)
    else:
        from app.tasks import service

        service.UrlConnector.fetch = fake_fetch

    task = create_url_batch_task(
        UrlBatchTaskRequest(
            name="Worker recovery task",
            urls=["https://example.com/jobs/worker"],
            parse_as_job=True,
        ),
        auto_run=False,
    )

    recovered_count = run_worker_once(limit=10)
    recovered = get_task(task.id)

    assert recovered_count == 1
    assert recovered.status == "completed"
    assert recovered.imported_count == 1


def test_company_career_task_discovers_same_origin_jobs(monkeypatch) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    index_html = """
    <html><body>
      <a href="/jobs/backend-engineer">Backend Engineer</a>
      <a href="https://example.com/jobs/frontend-engineer">Frontend Engineer</a>
      <a href="https://other.example.com/jobs/backend">Other backend</a>
      <a href="/about">About</a>
    </body></html>
    """

    def fake_fetch_html(self, url):
        return index_html

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text=(
                "Backend Engineer\nRequirements: Python FastAPI Redis MySQL. "
                "Responsibilities: build and operate reliable backend services for our customers."
            ),
            source_url=ref.url,
            source_type="web_page",
            item_type="job_post",
            metadata={},
        )

    monkeypatch.setattr(CompanyCareerConnector, "fetch_html", fake_fetch_html)
    monkeypatch.setattr("app.connectors.company_career.UrlConnector.fetch", fake_fetch)

    task = create_company_career_task(
        CompanyCareerTaskRequest(
            name="Company career test",
            start_urls=["https://example.com/careers"],
            keywords=["backend", "engineer"],
            max_pages=10,
            rate_limit_seconds=0,
            parse_as_job=True,
        )
    )

    assert task.connector_ids == ["company_career"]
    assert task.found_count == 2
    assert task.imported_count == 2
    assert task.parsed_job_count == 2
    assert all(item.source_url and item.source_url.startswith("https://example.com/jobs/") for item in task.items)
    assert not any("other.example.com" in (item.source_url or "") for item in task.items)


def test_job_board_search_task_discovers_public_listing_jobs() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    class JobBoardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/search"):
                body = b"""
                <html><body>
                  <a href="/jobs/backend-python">Backend Python Engineer</a>
                  <a href="/jobs/frontend-react">Frontend React Engineer</a>
                  <a href="/company/about">About us</a>
                </body></html>
                """
            elif self.path == "/jobs/backend-python":
                body = b"<html><body><h1>Backend Python Engineer</h1><p>Requirements: Python FastAPI Redis MySQL</p></body></html>"
            elif self.path == "/jobs/frontend-react":
                body = b"<html><body><h1>Frontend React Engineer</h1><p>Requirements: React TypeScript</p></body></html>"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), JobBoardHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        os.environ["LOCAL_JOB_AGENT_ALLOW_PRIVATE_URLS"] = "1"
        base_url = f"http://127.0.0.1:{server.server_port}"
        task = create_job_board_search_task(
            JobBoardSearchTaskRequest(
                name="Public listing search",
                start_urls=[f"{base_url}/search?q=engineer"],
                keywords=["engineer"],
                max_results=5,
                rate_limit_seconds=0,
                parse_as_job=True,
            )
        )
        jobs = list_jobs()

        assert task.connector_ids == ["job_board_search"]
        assert task.found_count == 2
        assert task.imported_count == 2
        assert task.parsed_job_count == 2
        assert {job.source_url for job in jobs} == {f"{base_url}/jobs/backend-python", f"{base_url}/jobs/frontend-react"}
    finally:
        os.environ.pop("LOCAL_JOB_AGENT_ALLOW_PRIVATE_URLS", None)
        server.shutdown()
        server.server_close()


def test_interview_report_extracts_stages_topics_and_questions() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="ByteDance backend interview",
            text=(
                "一面：项目深挖，问 Redis 缓存一致性？\n"
                "二面：MySQL 索引和事务？\n"
                "HR面：薪资沟通。\n"
                "Q: 讲一下线程池参数？"
            ),
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    report = create_interview_report_from_evidence(evidence.id)
    search = evidence_search_answer("Redis 缓存一致性", limit=2)

    assert "一面" in report.stages
    assert "二面" in report.stages
    assert "缓存" in report.topics or "Redis" in report.topics
    assert any("Redis" in question for question in report.questions)
    assert report.confidence_score >= 0.75
    assert search["citations"]


def test_preparation_report_combines_match_and_interview_evidence() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    job_evidence = import_text_evidence(
        TextImportRequest(
            title="Backend JD",
            text="Backend Engineer\n岗位要求：熟悉 Python FastAPI PostgreSQL Redis Docker",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(job_evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Prep Resume",
            text="Python backend developer. Built APIs with FastAPI and PostgreSQL.",
        )
    )
    interview_evidence = import_text_evidence(
        TextImportRequest(
            title="Backend interview evidence",
            text="一面：项目深挖。Q: Redis 缓存一致性？Q: Docker 镜像构建流程？",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    create_interview_report_from_evidence(interview_evidence.id)
    prep = create_preparation_report(resume.id, job.id)

    assert prep.focus_topics
    assert prep.action_items
    assert prep.citations
    assert any("Redis" in item or "Docker" in item for item in prep.risk_items + prep.action_items + prep.focus_topics)


def test_target_job_workspace_links_match_interviews_and_preparation() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    job_evidence = import_text_evidence(
        TextImportRequest(
            title="字节跳动大模型应用开发工程师",
            text="字节跳动 大模型应用开发工程师\n岗位要求：Python RAG Redis Docker",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(job_evidence.id)
    resume = import_resume(ResumeImportRequest(name="岗位定向简历", text="Python 工程师，做过 RAG 应用。"))
    interview_evidence = import_text_evidence(
        TextImportRequest(
            title="字节跳动大模型应用开发面经",
            text="字节跳动 大模型应用开发\n一面\n1. 如何评估 RAG 的召回效果？\n二面\nQ: Redis 缓存如何保证一致性？",
            source_url="https://www.nowcoder.com/discuss/123456",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    create_interview_report_from_evidence(interview_evidence.id)

    target = create_target_job(job.id, resume.id, "considering", 3, None)
    match = analyze_target_job(target.id)
    prep = prepare_target_job(target.id)
    workspace = get_workspace(target.id)

    assert match.total_score >= 0
    assert prep.action_items
    assert job.company_name_raw == "字节跳动"
    assert workspace.target_job.job["title"] == job.title
    assert workspace.latest_match and workspace.latest_match["job_post_id"] == job.id
    assert workspace.interview_intelligence["evidence_count"] == 1
    assert workspace.interview_intelligence["questions"]
    assert workspace.interview_intelligence["coverage"]["score"] > 0
    assert sum(workspace.interview_intelligence["coverage"]["tier_counts"].values()) == 1
    assert workspace.interview_intelligence["items"][0]["source_url"].startswith("https://www.nowcoder.com/")
    assert workspace.latest_preparation and workspace.latest_preparation["id"] == prep.id


def test_practice_and_debrief_flow_returns_real_questions_to_the_target() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    job_evidence = import_text_evidence(TextImportRequest(
        title="示例科技后端岗位", text="示例科技 Python 后端工程师\n要求：Python Redis Docker",
        source_type="manual_text", item_type="job_post",
    ))
    job = parse_evidence_as_job(job_evidence.id)
    resume = import_resume(ResumeImportRequest(name="后端简历", text="使用 Python 和 Redis 开发接口服务。"))
    target = create_target_job(job.id, resume.id, "considering", 1, None)
    analyze_target_job(target.id)
    prepare_target_job(target.id)

    items = generate_practice_plan(target.id)
    assert items
    updated = update_practice_item(target.id, items[0].id, PracticeItemUpdateRequest(
        user_answer="先说明系统边界，再讲真实项目。", status="practicing",
    ))
    assert updated.user_answer.startswith("先说明")
    assert updated.status == "practicing"

    debrief = create_debrief(target.id, InterviewDebriefCreateRequest(
        stage="一面", outcome="pending", difficulty=4,
        questions=["线上缓存击穿时如何止损？"], gaps=["故障复盘表达不够清楚"],
        next_action="补一版故障处理回答",
    ))
    refreshed = list_practice_items(target.id)

    assert debrief.evidence_item_id
    assert list_debriefs(target.id)[0].questions == ["线上缓存击穿时如何止损？"]
    assert any(item.source_type == "debrief" and "缓存击穿" in item.prompt for item in refreshed)
    assert get_workspace(target.id).target_job.status == "interviewing"


def test_target_interview_search_creates_bounded_nowcoder_browser_tasks() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Backend Engineer",
            text="Acme Company Backend Engineer\nRequirements: Python Redis",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    target = create_target_job(job.id, None, "considering", 0, None)
    run = create_interview_search(target.id)

    assert len(build_interview_queries("Acme Company", "高级 Backend Engineer")) == 4
    assert len(run.queries) == 4
    assert len(run.browser_task_ids) == 4
    assert all(item["source"] == "nowcoder" and item["page_limit"] == 3 for item in run.queries)
    tasks = list_browser_tasks()
    nowcoder_tasks = [item for item in tasks if item.platform == "nowcoder"]
    assert len(nowcoder_tasks) == 4
    assert all(item.query["artifact_kind"] == "interview_experience" for item in nowcoder_tasks)


def test_preparation_report_filters_explicit_other_company_interviews() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    job_evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Company Backend Engineer",
            text="Acme Company Backend Engineer\nRequirements: Python FastAPI Redis MySQL",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(job_evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Scoped Prep Resume",
            text="Backend engineer with Python and FastAPI experience.",
        )
    )
    target_evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Company Backend interview",
            text="Acme Company Backend interview\nQ: Redis cache consistency?\nQ: MySQL index design?",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    other_evidence = import_text_evidence(
        TextImportRequest(
            title="Other Company Backend interview",
            text="Other Company Backend interview\nQ: Redis cache consistency?\nQ: MySQL index design?",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    create_interview_report_from_evidence(target_evidence.id)
    create_interview_report_from_evidence(other_evidence.id)

    prep = create_preparation_report(resume.id, job.id)
    broad_prep = create_preparation_report(resume.id, job.id, interview_scope="broad_role")
    citation_ids = {citation.evidence_item_id for citation in prep.citations}
    broad_citation_ids = {citation.evidence_item_id for citation in broad_prep.citations}

    assert target_evidence.id in citation_ids
    assert other_evidence.id not in citation_ids
    assert prep.scope["interview_scope"] == "strict"
    assert target_evidence.id in broad_citation_ids
    assert other_evidence.id in broad_citation_ids
    assert broad_prep.scope["interview_scope"] == "broad_role"

    try:
        create_preparation_report(resume.id, job.id, interview_scope="invalid")
    except ValueError as exc:
        assert "interview_scope" in str(exc)
    else:
        raise AssertionError("invalid preparation scope should be rejected")


def test_model_settings_enforce_local_privacy() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    defaults = ensure_default_model_settings()
    updated = update_default_model_settings(
        ModelSettingsUpdate(
            provider="openai_compatible",
            base_url="http://127.0.0.1:1234/v1",
            model="local-chat",
            embedding_model="local-embed",
            local_only=True,
            allow_remote_resume=True,
            allow_remote_evidence=True,
        )
    )
    remote_allowed = update_default_model_settings(
        ModelSettingsUpdate(
            provider="openai_compatible",
            base_url="https://api.example.test/v1",
            model="remote-chat",
            embedding_model="remote-embed",
            local_only=False,
            allow_remote_resume=True,
            allow_remote_evidence=True,
        )
    )

    assert defaults["provider"] == "deepseek"
    assert defaults["local_only"] is False
    assert updated["local_only"] is True
    assert updated["allow_remote_resume"] is False
    assert updated["allow_remote_evidence"] is False
    assert remote_allowed["allow_remote_resume"] is True
    assert remote_allowed["allow_remote_evidence"] is True


def test_application_tracker_generates_guarded_materials() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Backend Engineer",
            text="Acme Backend Engineer\nRequirements: Python Redis Kafka MySQL",
            source_url="https://example.com/jobs/backend",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Application Resume",
            text="Backend engineer with Python and MySQL project experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )

    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))
    updated = generate_application_materials(application.id)

    assert updated.status == "ready"
    assert updated.source_url == "https://example.com/jobs/backend"
    assert updated.materials.source_url == "https://example.com/jobs/backend"
    assert any(fact["value"] == "Redis" for fact in updated.materials.confirmed_facts)
    assert any(fact["value"] == "Kafka" for fact in updated.materials.denied_facts)
    assert "Kafka" in updated.materials.do_not_claim
    assert any("denied" in item.lower() for item in updated.materials.checklist)


def test_local_memory_is_user_controlled_and_included_in_application_package() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Memory Backend Engineer",
            text="Memory Backend Engineer\nRequirements: Python Redis",
            source_url="https://example.com/jobs/memory",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(ResumeImportRequest(name="Memory Resume", text="Backend engineer with Python experience."))
    active = upsert_memory_item(
        MemoryUpsertRequest(
            memory_type="constraint",
            key="target_city",
            value="Shanghai only",
            source="user",
            note="User prefers local roles.",
        )
    )
    archived = upsert_memory_item(
        MemoryUpsertRequest(memory_type="preference", key="old_preference", value="Archive me", source="user")
    )
    update_memory_item(archived.id, MemoryUpdateRequest(status="archived"))

    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))
    updated = generate_application_materials(application.id)
    active_memory = list_memory_items()

    assert [item.id for item in active_memory] == [active.id]
    assert any(item["key"] == "target_city" and item["value"] == "Shanghai only" for item in updated.materials.user_memory)
    assert all(item["key"] != "old_preference" for item in updated.materials.user_memory)


def test_resume_export_uses_confirmed_facts_and_excludes_denied() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Platform Engineer",
            text="Acme Platform Engineer\nRequirements: Python Redis Kafka Docker",
            source_url="https://example.com/jobs/platform",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Export Resume",
            text="Backend engineer. Python appears in parser output but is not user confirmed.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user", note="used in cache project"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))

    export = generate_resume_export(application.id)

    assert export.format == "markdown"
    assert export.content_path.endswith(".md")
    assert "Redis" in export.content_text
    assert "used in cache project" in export.content_text
    assert "## Do Not Claim\n- Kafka" in export.content_text
    assert "- Python" in export.content_text
    assert export.content_text.index("## Needs User Evidence Before Adding") < export.content_text.index("- Python")
    assert "Python" in export.guardrails["excluded_inferred_facts"]
    assert "Kafka" in export.guardrails["do_not_claim"]
    assert export.guardrails["uses_only_confirmed_facts"] is True


def test_resume_html_export_uses_same_guardrails_and_writes_html() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme HTML Export Engineer",
            text="Acme HTML Export Engineer\nRequirements: Python Redis Kafka",
            source_url="https://example.com/jobs/html-export",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="HTML Export Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user", note="cache project"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))

    export = generate_resume_export(application.id, export_format="html")

    assert export.format == "html"
    assert export.content_path.endswith(".html")
    assert Path(export.content_path).exists()
    assert "<!doctype html>" in export.content_text
    assert "Generated only from user-confirmed facts" in export.content_text
    assert "Redis" in export.content_text
    assert "Kafka" in export.guardrails["do_not_claim"]
    assert "Python" in export.guardrails["excluded_inferred_facts"]
    assert export.guardrails["uses_only_confirmed_facts"] is True


def test_resume_latex_export_uses_same_guardrails_and_escapes_tex() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme LaTeX Export Engineer",
            text="Acme LaTeX Export Engineer\nRequirements: Python Redis Kafka",
            source_url="https://example.com/jobs/latex_export?track=a_b&src=unit",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="LaTeX_Export Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis_Cluster", status="confirmed", source="user", note="cache & queue project"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))

    export = generate_resume_export(application.id, export_format="latex")

    assert export.format == "latex"
    assert export.content_path.endswith(".tex")
    assert Path(export.content_path).exists()
    assert "\\documentclass" in export.content_text
    assert "Generated only from user-confirmed facts" in export.content_text
    assert "LaTeX\\_Export Resume" in export.content_text
    assert "Redis\\_Cluster" in export.content_text
    assert "cache \\& queue project" in export.content_text
    assert "a\\_b\\&src=unit" in export.content_text
    assert "Kafka" in export.guardrails["do_not_claim"]
    assert "Python" in export.guardrails["excluded_inferred_facts"]
    assert export.guardrails["uses_only_confirmed_facts"] is True


def test_resume_pdf_export_uses_html_source_and_optional_local_renderer(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme PDF Export Engineer",
            text="Acme PDF Export Engineer\nRequirements: Python Redis Kafka",
            source_url="https://example.com/jobs/pdf-export",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="PDF Export Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user", note="cache project"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))

    def fake_pdf_writer(html_content, output_path):
        assert "<!doctype html>" in html_content
        output_path.write_bytes(b"%PDF-1.4\n% local test pdf\n")

    if monkeypatch is not None:
        monkeypatch.setattr("app.applications.service.write_pdf_file", fake_pdf_writer)
    else:
        from app.applications import service

        service.write_pdf_file = fake_pdf_writer

    export = generate_resume_export(application.id, export_format="pdf")

    assert export.format == "pdf"
    assert export.content_path.endswith(".pdf")
    assert Path(export.content_path).read_bytes().startswith(b"%PDF-")
    assert "<!doctype html>" in export.content_text
    assert "Generated only from user-confirmed facts" in export.content_text
    assert "Kafka" in export.guardrails["do_not_claim"]
    assert "Python" in export.guardrails["excluded_inferred_facts"]
    assert export.guardrails["uses_only_confirmed_facts"] is True


def test_resume_optimization_splits_confirmed_unconfirmed_and_denied_claims() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Backend Optimization",
            text="Acme Backend Engineer\nRequirements: Python Redis Kafka Docker",
            source_url="https://example.com/jobs/optimization",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Optimization Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))

    optimization = generate_resume_optimization(application.id)

    assert any(item["text"] == "Redis" for item in optimization.direct_edits)
    assert any(item["text"] == "Python" and item["action"] == "confirm_before_adding" for item in optimization.needs_confirmation)
    assert any(item["text"] == "Docker" and item["action"] == "confirm_before_adding" for item in optimization.needs_confirmation)
    assert any(item["text"] == "Kafka" and item["action"] == "do_not_add" for item in optimization.forbidden_claims)
    assert optimization.guardrails["no_fabrication"] is True
    assert optimization.guardrails["direct_edits_require_status"] == "confirmed"


def test_resume_optimization_apply_requires_confirmation_and_updates_facts() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Apply Optimization",
            text="Acme Apply Optimization Engineer\nRequirements: Python Redis Kafka Docker",
            source_url="https://example.com/jobs/apply-optimization",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Apply Optimization Resume",
            text="Backend engineer with Python API experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))
    optimization = generate_resume_optimization(application.id)
    docker_index = next(index for index, item in enumerate(optimization.needs_confirmation) if item["text"] == "Docker")

    applied = apply_resume_optimization(
        optimization.id,
        ResumeOptimizationApplyRequest(
            items=[
                {"source": "direct_edits", "index": 0},
                {"source": "needs_confirmation", "index": docker_index, "status": "confirmed", "note": "User confirmed Docker project."},
            ]
        ),
    )
    facts = list_resume_facts(resume.id)
    versions = list_resume_versions(resume.id)

    assert applied.guardrails["requires_user_confirmation"] is True
    assert applied.guardrails["forbidden_claims_never_applied"] is True
    assert len(applied.applied_facts) == 1
    assert applied.applied_facts[0]["value"] == "Docker"
    assert any(item["reason"] == "only needs_confirmation items can be applied" for item in applied.skipped)
    assert any(fact.value == "Docker" and fact.status == "confirmed" for fact in facts)
    assert any(version.summary == "confirmed skill: Docker" for version in versions)
    assert not any(fact.value == "Kafka" and fact.status == "confirmed" for fact in facts)


def test_resume_delete_removes_resume_artifacts_and_detaches_applications() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Resume Delete JD",
            text="Acme Resume Delete Engineer\nRequirements: Python Redis Kafka",
            source_url="https://example.com/jobs/resume-delete",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Delete Resume",
            text="Python backend engineer with Redis experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user"),
    )
    match = analyze_match(resume.id, job.id)
    prep = create_preparation_report(resume.id, job.id, interview_scope="all")
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))
    generate_application_materials(application.id)
    export = generate_resume_export(application.id)
    optimization = generate_resume_optimization(application.id)

    conn = get_connection()
    try:
        resume_artifact_id = conn.execute("SELECT artifact_id FROM resumes WHERE id = ?", (resume.id,)).fetchone()["artifact_id"]
        resume_evidence_id = conn.execute("SELECT id FROM evidence_items WHERE artifact_id = ?", (resume_artifact_id,)).fetchone()["id"]
    finally:
        conn.close()
    raw_path = Path(get_evidence_text(resume_evidence_id, "raw").path)
    snapshot_path = Path(get_evidence_text(resume_evidence_id, "snapshot").path)
    match_evidence_id = match.evidence_item_id
    assert match_evidence_id
    match_raw_path = Path(get_evidence_text(match_evidence_id, "raw").path)
    export_path = Path(export.content_path)

    deleted = delete_resume(resume.id)

    assert deleted.deleted is True
    assert deleted.resume_id == resume.id
    assert deleted.artifact_id == resume_artifact_id
    assert not raw_path.exists()
    assert not snapshot_path.exists()
    assert not match_raw_path.exists()
    assert not export_path.exists()
    try:
        get_resume(resume.id)
    except KeyError:
        pass
    else:
        raise AssertionError("deleted resume should not be readable")
    try:
        get_evidence_item(resume_evidence_id)
    except KeyError:
        pass
    else:
        raise AssertionError("deleted resume evidence should not be readable")

    conn = get_connection()
    try:
        app_row = conn.execute("SELECT resume_id, materials_json FROM applications WHERE id = ?", (application.id,)).fetchone()
        assert app_row is not None
        assert app_row["resume_id"] is None
        assert app_row["materials_json"] == "{}"
        assert conn.execute("SELECT COUNT(*) AS count FROM resume_facts WHERE resume_id = ?", (resume.id,)).fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM match_reports WHERE id = ?", (match.id,)).fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM evidence_items WHERE id = ?", (match_evidence_id,)).fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM preparation_reports WHERE id = ?", (prep.id,)).fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM resume_exports WHERE id = ?", (export.id,)).fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM resume_optimization_reports WHERE id = ?", (optimization.id,)).fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM raw_artifacts WHERE id = ?", (resume_artifact_id,)).fetchone()["count"] == 0
    finally:
        conn.close()


def test_application_events_track_manual_next_steps_and_reminders() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Application Events",
            text="Acme Backend Engineer\nRequirements: Python Redis",
            source_url="https://example.com/jobs/events",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    application = create_application(ApplicationCreateRequest(job_post_id=job.id))

    seeded = list_application_events(application.id)
    reminder = create_application_event(
        application.id,
        ApplicationEventCreateRequest(
            event_type="deadline",
            title="Written test deadline",
            note="Finish before Sunday night",
            due_at="2026-08-01T20:00:00Z",
        ),
    )
    updated = update_application_event(reminder.id, ApplicationEventUpdateRequest(status="done"))
    open_items = list_application_events(application.id, include_done=False)

    assert len(seeded) == 2
    assert any(item.event_type == "open_source" and item.source_url == "https://example.com/jobs/events" for item in seeded)
    assert any(item.event_type == "submit" for item in seeded)
    assert reminder.due_at == "2026-08-01T20:00:00Z"
    assert updated.status == "done"
    assert reminder.id not in {item.id for item in open_items}


def test_application_is_idempotent_syncs_target_stage_and_surfaces_reminders() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(TextImportRequest(
        title="投递状态闭环",
        text="示例科技 Python 后端工程师\n上海\n岗位要求：Python Redis",
        source_type="manual_text", item_type="job_post",
    ))
    job = parse_evidence_as_job(evidence.id)
    target = create_target_job(job.id, None, "considering", 0, None)

    first = create_application(ApplicationCreateRequest(job_post_id=job.id, notes="首次记录"))
    repeated = create_application(ApplicationCreateRequest(job_post_id=job.id, notes="补充备注"))
    updated = update_application(first.id, ApplicationUpdateRequest(status="interview"))
    reminder = create_application_event(
        first.id,
        ApplicationEventCreateRequest(event_type="interview", title="准备二面", due_at="2026-08-03T10:00:00+08:00"),
    )

    conn = get_connection()
    try:
        application_count = conn.execute(
            "SELECT COUNT(*) AS count FROM applications WHERE job_post_id=?", (job.id,)
        ).fetchone()["count"]
    finally:
        conn.close()

    assert repeated.id == first.id
    assert repeated.notes == "补充备注"
    assert application_count == 1
    assert updated.status == "interview"
    assert get_workspace(target.id).target_job.status == "interviewing"
    assert any(item.kind == "application_action" and item.related_id == first.id and reminder.title in item.title for item in list_action_inbox())


def test_browser_assist_generates_manual_only_prefill_and_event() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Acme Browser Assist",
            text="Acme Browser Assist Engineer\nRequirements: Python Redis Kafka",
            source_url="https://example.com/jobs/browser-assist",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    resume = import_resume(
        ResumeImportRequest(
            name="Browser Assist Resume",
            text="Backend engineer with Python experience.",
        )
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Redis", status="confirmed", source="user"),
    )
    upsert_resume_fact(
        resume.id,
        ResumeFactUpsertRequest(fact_type="skill", value="Kafka", status="denied", source="user"),
    )
    application = create_application(ApplicationCreateRequest(job_post_id=job.id, resume_id=resume.id))

    assist = generate_browser_assist(application.id)
    events = list_application_events(application.id)

    assert assist.source_url == "https://example.com/jobs/browser-assist"
    assert any("No automatic submission" in item for item in assist.safety_guardrails)
    assert any("Submit manually" in item for item in assist.manual_steps)
    assert "skill: Redis" in assist.prefill_notes
    assert "Kafka" in assist.prefill_notes
    assert any(event.id in assist.event_ids and event.event_type == "note" for event in events)


def test_document_text_extraction_for_text_and_html() -> None:
    text, text_connector = extract_document_text("note.md", b"# JD\nRedis")
    html, html_connector = extract_document_text(
        "page.html",
        b"<html><body><h1>JD</h1><script>bad()</script><p>MySQL</p></body></html>",
    )

    assert text == "# JD\nRedis"
    assert text_connector == "text_file"
    assert "JD" in html
    assert "MySQL" in html
    assert "bad()" not in html
    assert html_connector == "text_file"


def test_document_pdf_and_image_import_paths(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    from app.connectors import documents

    def fake_pdf(raw):
        return "PDF Backend JD requires Python Redis"

    def fake_image(raw):
        return "Screenshot interview asks MySQL index"

    if monkeypatch is not None:
        monkeypatch.setattr(documents, "extract_pdf_text", fake_pdf)
        monkeypatch.setattr(documents, "extract_image_text", fake_image)
    else:
        documents.extract_pdf_text = fake_pdf
        documents.extract_image_text = fake_image

    pdf_text, pdf_connector = documents.extract_document_text("job.pdf", b"%PDF")
    image_text, image_connector = documents.extract_document_text("interview.png", b"PNG")

    assert pdf_connector == "pdf_file"
    assert image_connector == "image_ocr"

    import asyncio

    pdf_result = asyncio.run(fetch_extracted_document("job.pdf", pdf_text, pdf_connector, "job_post"))
    image_result = asyncio.run(fetch_extracted_document("interview.png", image_text, image_connector, "interview_exp"))
    pdf_evidence = import_fetch_result(pdf_result)
    image_evidence = import_fetch_result(image_result)

    assert pdf_evidence.item_type == "job_post"
    assert "Python" in pdf_evidence.body_text
    assert image_evidence.item_type == "interview_exp"
    assert "MySQL" in image_evidence.body_text


def test_structured_json_import_creates_job_evidence_and_posts() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    payload = json.dumps(
        [
            {
                "title": "Backend Engineer",
                "company": "Acme",
                "source_url": "https://example.com/jobs/backend",
                "source_type": "job_board",
                "requirements": "Python FastAPI Redis",
                "responsibilities": "Build backend services",
            }
        ]
    ).encode("utf-8")

    result = import_structured_evidence_file("jobs.json", payload, default_item_type="job_post", parse_as_job=True)
    jobs = list_jobs()

    assert result.imported_count == 1
    assert result.parsed_job_count == 1
    assert result.errors == []
    assert result.items[0].source_url == "https://example.com/jobs/backend"
    assert jobs[0].title == "Backend Engineer"
    assert "Python" in jobs[0].skills


def test_structured_csv_import_creates_interview_reports() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    payload = (
        "title,company,role,questions,source_url,item_type\n"
        "Acme Company backend interview,Acme Company,Backend Engineer,Q: Redis cache consistency? Q: MySQL index?,https://example.com/interview,interview_exp\n"
    ).encode("utf-8")

    result = import_structured_evidence_file("interviews.csv", payload, default_item_type="interview_exp", parse_as_job=False)
    reports = list_interview_reports()

    assert result.imported_count == 1
    assert result.parsed_job_count == 0
    assert result.items[0].item_type == "interview_exp"
    assert reports[0].company and "Acme" in reports[0].company
    assert any("Redis" in question for question in reports[0].questions)


def test_search_intent_extracts_editable_mainland_job_filters() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    result = analyze_search_intent(SearchIntentRequest(
        text="想在上海或杭州找 1-3 年经验的后端全职社招岗位，优先中型公司，不考虑外包和销售。"
    ))

    assert result.roles == ["后端开发"]
    assert result.cities == ["上海", "杭州"]
    assert result.experience == "1-3年"
    assert result.candidate_type == "社招"
    assert result.job_type == "全职"
    assert result.company_sizes == ["100-499人", "500-999人"]
    assert any("外包" in item for item in result.exclude_keywords)


def test_search_direction_supports_multiple_experience_and_candidate_type_filters() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    intent = analyze_search_intent(SearchIntentRequest(
        text="想找 1-3年或3-5年的后端岗位，校招和实习都可以。"
    ))
    target = upsert_target(JobSearchTargetUpsert(
        name="多选方向", roles=["后端开发"],
        experiences=["1-3年", "3-5年"], candidate_types=["校招", "实习"],
    ))
    plan = create_plan(SearchPlanCreateRequest(
        target_id=target.id, include_public_search=False,
        platform_modes=["condition_form"], platform_connectors=["boss_browser"],
    ))

    assert intent.experiences == ["1-3年", "3-5年"]
    assert intent.candidate_types == ["校招", "实习"]
    assert target.experiences == ["1-3年", "3-5年"]
    assert target.candidate_types == ["校招", "实习"]
    assert plan.steps[0].query["experiences"] == ["1-3年", "3-5年"]
    assert plan.steps[0].query["candidate_types"] == ["校招", "实习"]


def test_recommendations_drop_invalid_and_unrelated_jobs_and_assign_priority() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(
        name="后端岗位", roles=["后端开发"], cities=["上海"], include_keywords=["Redis"]
    ))
    valid = parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="后端开发工程师",
        text="示例科技 后端开发工程师\n上海\n负责后端服务设计与开发，岗位要求 Python、Redis、MySQL，参与系统稳定性和性能优化。",
        source_type="job_board", item_type="job_post",
    )).id)
    parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="下载App, 不错过Boss每一条消息",
        text="下载App, 不错过Boss每一条消息。这里不是岗位详情，只是招聘网站的通用下载提示和导航占位内容。",
        source_type="job_board", item_type="job_post",
    )).id)
    parse_evidence_as_job(import_text_evidence(TextImportRequest(
        title="销售顾问",
        text="示例公司 销售顾问\n上海\n负责客户开发、电话沟通、销售转化、维护客户关系并完成每月销售业绩目标。",
        source_type="job_board", item_type="job_post",
    )).id)

    result = list_recommendations(target.id)

    assert [item.job.id for item in result.items] == [valid.id]
    assert result.items[0].priority_rank == 1
    assert result.items[0].priority_label in {"优先看", "值得看"}


def test_clear_all_jobs_removes_job_sources_search_runs_and_platform_tasks() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="清理测试", roles=["后端开发"]))
    evidence = import_text_evidence(TextImportRequest(
        title="待清理岗位", text="示例科技 后端开发工程师\n负责后端系统开发，要求 Python Redis MySQL，参与服务设计、测试和上线。",
        source_type="job_board", item_type="job_post",
    ))
    parse_evidence_as_job(evidence.id)
    create_browser_task(BrowserTaskCreateRequest(platform="boss", mode="condition_form", query={"roles": ["后端开发"]}))
    create_daily_search_run(DailySearchRunCreateRequest(target_id=target.id, include_public_search=False))

    result = clear_all_jobs()

    assert result.deleted_jobs == 1
    assert result.deleted_evidence == 1
    assert result.cancelled_browser_tasks >= 1
    assert result.cleared_search_runs == 1
    assert list_jobs() == []
    assert list_evidence() == []
    assert list_browser_tasks() == []
    assert not any(item.kind in {"browser_ready", "browser_action"} for item in list_action_inbox())


def test_evidence_raw_and_snapshot_text_are_readable() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Raw snapshot test",
            text="Original JD text with Redis",
            source_type="manual_text",
            item_type="job_post",
        )
    )

    raw = get_evidence_text(evidence.id, "raw")
    snapshot = get_evidence_text(evidence.id, "snapshot")

    assert raw.text == "Original JD text with Redis"
    assert snapshot.text == raw.text
    assert raw.kind == "raw"
    assert snapshot.kind == "snapshot"

    try:
        get_evidence_text(evidence.id, "other")
    except ValueError as exc:
        assert "raw or snapshot" in str(exc)
    else:
        raise AssertionError("invalid evidence text kind should be rejected")


def test_evidence_delete_removes_artifact_snapshot_and_derived_job() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Delete me JD",
            text="Delete me Backend Engineer\nRequirements: Python Redis",
            source_type="manual_text",
            item_type="job_post",
        )
    )
    job = parse_evidence_as_job(evidence.id)
    raw_path = Path(get_evidence_text(evidence.id, "raw").path)
    snapshot_path = Path(get_evidence_text(evidence.id, "snapshot").path)

    deleted = delete_evidence(evidence.id)

    assert deleted.deleted is True
    assert deleted.evidence_id == evidence.id
    assert deleted.artifact_id == evidence.artifact_id
    assert not raw_path.exists()
    assert not snapshot_path.exists()
    assert list_jobs() == []
    try:
        get_evidence_item(evidence.id)
    except KeyError:
        pass
    else:
        raise AssertionError("deleted evidence should not be readable")

    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) AS count FROM raw_artifacts").fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM source_snapshots").fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM evidence_chunks").fetchone()["count"] == 0
        assert conn.execute("SELECT COUNT(*) AS count FROM job_posts WHERE id = ?", (job.id,)).fetchone()["count"] == 0
    finally:
        conn.close()


def test_evidence_delete_rejects_resume_backed_evidence() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    resume = import_resume(
        ResumeImportRequest(
            name="Protected Resume",
            text="Python backend engineer with Redis experience.",
        )
    )
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id FROM evidence_items WHERE artifact_id = ?",
            (conn.execute("SELECT artifact_id FROM resumes WHERE id = ?", (resume.id,)).fetchone()["artifact_id"],),
        ).fetchone()
    finally:
        conn.close()

    try:
        delete_evidence(row["id"])
    except ValueError as exc:
        assert "backs a resume" in str(exc)
    else:
        raise AssertionError("resume-backed evidence delete should be rejected")


def test_rag_settings_index_and_adapter_fallback() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    initial = ensure_default_rag_settings()
    evidence = import_text_evidence(
        TextImportRequest(
            title="RAG adapter test",
            text="Redis cache consistency and MySQL index design",
            source_type="manual_text",
            item_type="interview_exp",
        )
    )
    rebuilt = rebuild_default_rag_index()
    lexical_answer = evidence_search_answer("Redis MySQL", limit=5)
    hybrid = update_rag_settings(
        RagSettingsUpdate(
            retriever="hybrid",
            vector_store="qdrant",
            embedding_provider="ollama",
            embedding_model="local-embed",
            top_k=3,
            min_score=0,
        )
    )
    hybrid_answer = evidence_search_answer("Redis MySQL", limit=5)

    assert initial.settings.retriever == "lexical"
    assert rebuilt.index.chunk_count >= 1
    assert evidence.id in {citation["evidence_item_id"] for citation in lexical_answer["citations"]}
    assert lexical_answer["retriever"] == "lexical"
    assert hybrid.settings.retriever == "hybrid"
    assert hybrid.index.status == "pending_adapter"
    assert hybrid_answer["retriever"] == "hybrid"
    assert len(hybrid_answer["citations"]) <= 3


def test_rag_answer_downgrades_low_credibility_evidence() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Low credibility interview note",
            text="Redis cache consistency written test detail from an unverified note.",
            source_type="manual_text",
            item_type="interview_exp",
        )
    )
    update_evidence_credibility(evidence.id, 0.31)

    answer = evidence_search_answer("Redis cache consistency", limit=5)

    assert answer["low_confidence"] is True
    assert answer["answer"].startswith("Low-confidence local evidence only")
    assert "confirmed conclusion" in answer["answer"]
    assert answer["citations"][0]["evidence_item_id"] == evidence.id
    assert answer["citations"][0]["credibility"] == 0.31


def test_sqlite_vector_rag_index_and_retrieval() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="SQLite vector RAG",
            text="Redis cache consistency and MySQL transaction isolation",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )

    vector_status = update_rag_settings(
        RagSettingsUpdate(
            retriever="vector",
            vector_store="sqlite",
            embedding_provider="local_hash",
            embedding_model="local-hash-v1",
            top_k=5,
            min_score=0,
        )
    )
    vector_answer = evidence_search_answer("Redis MySQL", limit=5)

    conn = get_connection()
    try:
        embedding_count = conn.execute("SELECT COUNT(*) AS count FROM rag_embeddings").fetchone()["count"]
    finally:
        conn.close()

    assert vector_status.index.status == "ready"
    assert vector_status.index.metadata["fallback"] is False
    assert vector_status.index.metadata["indexed_chunk_count"] == embedding_count
    assert embedding_count >= 1
    assert vector_answer["retriever"] == "vector"
    assert vector_answer["citations"][0]["evidence_item_id"] == evidence.id

    hybrid_status = update_rag_settings(
        RagSettingsUpdate(
            retriever="hybrid",
            vector_store="sqlite",
            embedding_provider="local_hash",
            embedding_model="local-hash-v1",
            top_k=5,
            min_score=0,
        )
    )
    hybrid_answer = evidence_search_answer("transaction Redis", limit=5)

    assert hybrid_status.index.status == "ready"
    assert hybrid_answer["retriever"] == "hybrid"
    assert hybrid_answer["citations"][0]["evidence_item_id"] == evidence.id


def test_sqlite_vector_rag_can_use_ollama_embedding_endpoint() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_text_evidence(
        TextImportRequest(
            title="Ollama vector RAG",
            text="Redis cache consistency and MySQL transaction isolation",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )

    class MockOllamaEmbeddingHandler(BaseHTTPRequestHandler):
        requests: list[dict] = []

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            self.__class__.requests.append({"path": self.path, "body": body})
            payload = json.dumps({"embedding": [1.0, 0.0, 0.0]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), MockOllamaEmbeddingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        update_default_model_settings(
            ModelSettingsUpdate(
                provider="ollama",
                base_url=f"http://127.0.0.1:{server.server_port}",
                model="qwen2.5",
                embedding_model="mock-embed",
                local_only=True,
            )
        )
        status = update_rag_settings(
            RagSettingsUpdate(
                retriever="vector",
                vector_store="sqlite",
                embedding_provider="ollama",
                embedding_model="mock-embed",
                top_k=5,
                min_score=0,
            )
        )
        answer = evidence_search_answer("Redis cache", limit=5)
    finally:
        server.shutdown()
        server.server_close()


        thread.join(timeout=5)

    assert status.index.status == "ready"
    assert status.index.metadata["embedding_provider"] == "ollama"
    assert status.index.metadata["embedding_model"] == "mock-embed"
    assert status.index.metadata["dimensions"] == 3
    assert status.index.metadata["indexed_chunk_count"] >= 1
    assert answer["retriever"] == "vector"
    assert answer["citations"][0]["evidence_item_id"] == evidence.id
    assert any(item["path"] == "/api/embeddings" for item in MockOllamaEmbeddingHandler.requests)
    assert any(item["body"]["model"] == "mock-embed" for item in MockOllamaEmbeddingHandler.requests)


def test_remote_embedding_endpoint_requires_remote_evidence_permission() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    import_text_evidence(
        TextImportRequest(
            title="Remote embedding guard",
            text="Redis cache consistency and MySQL transaction isolation",
            source_type="forum_interview",
            item_type="interview_exp",
        )
    )
    update_default_model_settings(
        ModelSettingsUpdate(
            provider="openai_compatible",
            base_url="https://api.example.com",
            model="qwen2.5",
            embedding_model="remote-embed",
            local_only=False,
            allow_remote_evidence=False,
        )
    )

    status = update_rag_settings(
        RagSettingsUpdate(
            retriever="vector",
            vector_store="sqlite",
            embedding_provider="openai_compatible",
            embedding_model="remote-embed",
            top_k=5,
            min_score=0,
        )
    )

    assert status.index.status == "embedding_error"
    assert status.index.metadata["fallback"] is True
    assert "allow_remote_evidence" in status.index.metadata["error"]


def test_job_search_agent_builds_company_public_and_platform_steps() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(
        JobSearchTargetUpsert(
            name="上海 Java 社招", roles=["Java 后端", "服务端开发"], cities=["上海"],
            salary_min_k=20, salary_max_k=35, candidate_type="社招",
            include_keywords=["AI"], exclude_keywords=["外包"],
        )
    )
    company = upsert_company(
        TargetCompanyUpsert(
            name="Acme", aliases=["Acme China"], official_url="https://example.com",
            career_url="https://example.com/careers", target_keywords=["backend"],
        )
    )

    plan = create_plan(
        SearchPlanCreateRequest(
            target_id=target.id, company_ids=[company.id], include_public_search=True,
            max_results_per_step=10, max_pages_per_company=8, max_depth=2,
            rate_limit_seconds=0.2, platform_modes=["condition_form"],
        )
    )

    assert any(step.connector_id == "company_career" for step in plan.steps)
    assert len([step for step in plan.steps if step.connector_id == "web_job_search"]) == 2
    assert not any(step.connector_id == "company_official_browser" for step in plan.steps)
    platform_steps = [step for step in plan.steps if step.connector_id.endswith("_browser")]
    assert len(platform_steps) == 3
    assert all(step.requires_user_action for step in platform_steps)
    assert plan.estimated_pages == 28


def test_platform_only_search_plan_pauses_for_user_action() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="目标", roles=["后端"]))
    plan = create_plan(
        SearchPlanCreateRequest(target_id=target.id, include_public_search=False, platform_modes=["current_page"])
    )

    executed = execute_plan(plan.id)

    assert executed.status == "waiting_user"
    assert all(step.status == "waiting_user" for step in executed.steps)
    assert all("验证码" in (step.user_action_reason or "") for step in executed.steps)


def test_plan_with_partial_import_failure_is_finished_not_running() -> None:
    assert _aggregate_plan_status(["completed", "partial_failed"]) == "partial_failed"
    assert _aggregate_plan_status(["completed", "failed"]) == "partial_failed"
    assert _aggregate_plan_status(["completed", "running"]) == "running"


def test_saving_direction_supersedes_old_plan_and_browser_prompts() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="旧方向", roles=["前端开发"]))
    plan = create_plan(
        SearchPlanCreateRequest(
            target_id=target.id, include_public_search=False,
            platform_modes=["current_page"], platform_connectors=["boss_browser"],
        )
    )
    executed = execute_plan(plan.id)
    assert executed.status == "waiting_user"

    updated = upsert_target(
        JobSearchTargetUpsert(name="新方向", roles=["后端开发"], candidate_types=["校招", "实习"]),
        target.id,
    )

    assert updated.roles == ["后端开发"]
    assert get_plan(plan.id).status == "superseded"
    assert all(step.status == "cancelled" for step in get_plan(plan.id).steps)
    assert not any(item.id.startswith("browser-ready:") for item in list_action_inbox())


def test_company_career_connector_follows_limited_depth_navigation() -> None:
    connector = CompanyCareerConnector()
    pages = {
        "https://example.com/careers": '<a href="/careers/engineering">Engineering</a>',
        "https://example.com/careers/engineering": '<a href="/jobs/backend-python">Backend Python Engineer</a>',
    }
    connector.fetch_html = lambda url: pages[url]  # type: ignore[method-assign]

    results = asyncio.run(
        connector.search(
            SearchQuery(
                keyword="backend",
                filters={
                    "start_urls": ["https://example.com/careers"], "max_pages": 10,
                    "max_depth": 2, "rate_limit_seconds": 0.2,
                },
            )
        )
    )

    assert [item.url for item in results] == ["https://example.com/jobs/backend-python"]


def test_company_career_extracts_json_ld_and_data_url_jobs() -> None:
    html = """
    <html><body>
      <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"JobPosting",
         "title":"Machine Learning Engineer","url":"/careers/detail/987654"}
      </script>
      <button data-url="/jobs/backend/123456">Backend Engineer</button>
    </body></html>
    """

    structured = extract_structured_job_links("https://www.acme.com/careers", html)
    links = extract_links("https://www.acme.com/careers", html)

    assert [(item.title, item.url) for item in structured] == [
        ("Machine Learning Engineer", "https://www.acme.com/careers/detail/987654")
    ]
    assert [(item.title, item.url) for item in links] == [
        ("Backend Engineer", "https://www.acme.com/jobs/backend/123456")
    ]

    assert extract_links("https://www.acme.com/careers", '<a href="">Empty target</a>') == []
    accessible = extract_links(
        "https://www.acme.com/careers",
        '<a href="/job/342222" aria-labelledby="342222" data-lja-title="Principal Software Engineer"></a>',
    )
    assert [(item.title, item.url) for item in accessible] == [
        ("Principal Software Engineer", "https://www.acme.com/job/342222")
    ]


def test_company_career_fetch_html_accepts_missing_content_type(monkeypatch) -> None:
    from app.connectors import company_career

    class HeaderlessResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def geturl(self):
            return "https://jobs.example.com/careers"

        def read(self, _size=-1):
            return b"<html><title>Careers</title></html>"

    monkeypatch.setattr(company_career, "validate_public_http_url", lambda _url: None)
    monkeypatch.setattr(company_career.urllib.request, "urlopen", lambda *_args, **_kwargs: HeaderlessResponse())

    assert "Careers" in CompanyCareerConnector().fetch_html("https://jobs.example.com/careers")


def test_company_career_extracts_job_records_from_dynamic_json() -> None:
    payload = {
        "data": {"list": [
            {"id": 31967, "name": "后端开发工程师", "description": "1、负责服务架构设计、开发和稳定性建设。" * 4,
             "requirement": "熟悉 Python、数据库和分布式系统。", "workPlaceList": [{"name": "北京"}],
             "detailUrl": "/social/job/31967"},
            {"id": "filter-1", "name": "职位类别", "description": "太短"},
        ]}
    }

    records = extract_dynamic_job_records(payload, "https://jobs.example.com/social")

    assert len(records) == 1
    assert records[0]["job_id"] == "31967"
    assert "任职要求" in records[0]["text"]
    assert "北京" in records[0]["text"]
    assert dynamic_record_url(records[0]["page_url"], records[0]["job_id"], records[0]["detail_url"]) == (
        "https://jobs.example.com/social/job/31967"
    )


def test_bytedance_search_entry_and_detail_follow_candidate_type() -> None:
    campus_url = preferred_search_urls(
        ["https://jobs.bytedance.com/experienced/"], ["后端开发"], ["校招", "实习"]
    )[0]
    social_url = preferred_search_urls(
        ["https://jobs.bytedance.com/experienced/"], ["后端开发"], ["社招"]
    )[0]

    assert campus_url.startswith("https://jobs.bytedance.com/campus/position?")
    assert social_url.startswith("https://jobs.bytedance.com/experienced/position?")
    assert dynamic_record_url(campus_url, "12345") == (
        "https://jobs.bytedance.com/campus/position/12345/detail"
    )


def test_student_search_entries_use_real_campus_and_internship_channels() -> None:
    candidate_types = ["校招", "实习"]

    assert preferred_search_urls(
        ["https://careers.tencent.com/zh-cn/"], ["后端开发"], candidate_types
    ) == ["https://join.qq.com/"]
    assert preferred_search_urls(
        ["https://zhaopin.kuaishou.cn/"], ["后端开发"], candidate_types
    ) == ["https://campus.kuaishou.cn/recruit/campus/e/#/campus/jobs/"]
    assert preferred_search_urls(
        ["https://jobs.bilibili.com/"], ["后端开发"], candidate_types
    ) == [
        "https://jobs.bilibili.com/campus/positions?type=0",
        "https://jobs.bilibili.com/campus/positions?type=3",
    ]
    assert preferred_search_urls(
        ["https://hr.xiaomi.com/job"], ["后端开发"], candidate_types
    ) == [
        "https://xiaomi.jobs.f.mioffice.cn/internship/",
        "https://xiaomi.jobs.f.mioffice.cn/campus/",
    ]
    assert preferred_search_urls(
        ["https://talent.antgroup.com/"], ["后端开发"], candidate_types
    ) == ["https://talent.antgroup.com/campus-full-list"]


def test_dynamic_student_records_keep_structured_city_and_candidate_type() -> None:
    payload = {"result": {"list": [{
        "id": 12763,
        "name": "强化学习算法研究员",
        "description": "负责强化学习和多模态模型的研发与落地。" * 5,
        "positionDemand": "熟悉 Python、PyTorch 和大模型训练。",
        "workLocationDicts": [{"name": "深圳", "code": "Shenzhen"}, {"name": "上海", "code": "shanghai"}],
    }]}}

    records = extract_dynamic_job_records(
        payload, "https://campus.kuaishou.cn/recruit/campus/e/#/campus/jobs/", allow_listing=True,
    )

    assert len(records) == 1
    assert "工作地点：深圳、上海" in records[0]["text"]
    assert "招聘类型：校园招聘" in records[0]["text"]
    assert dynamic_record_url(records[0]["page_url"], records[0]["job_id"]) == (
        "https://campus.kuaishou.cn/recruit/campus/e/#/campus/job-info/12763"
    )


def test_dynamic_student_records_support_xiaomi_city_info_and_intern_type() -> None:
    payload = {"data": {"job_post_list": [{
        "id": "7671097989041998107", "title": "AI属性工程师-2027届",
        "description": "负责协助团队将大模型能力落地到研发流程。" * 5,
        "requirement": "本科及以上在读，掌握 Python 和 Agent 应用开发。",
        "city_info": {"code": "CT_125", "name": "上海", "en_name": "Shanghai"},
        "recruit_type": {"id": "202", "name": "实习", "en_name": "Intern"},
    }]}}

    records = extract_dynamic_job_records(
        payload, "https://xiaomi.jobs.f.mioffice.cn/internship/", allow_listing=True,
    )

    assert "工作地点：上海" in records[0]["text"]
    assert "招聘类型：实习" in records[0]["text"]
    assert dynamic_record_url(records[0]["page_url"], records[0]["job_id"]) == (
        "https://xiaomi.jobs.f.mioffice.cn/internship/position/7671097989041998107/detail"
    )


def test_dynamic_job_cards_enrich_and_prioritize_target_city_internships() -> None:
    records = [
        {"job_id": "1", "title": "后端开发实习生", "text": "岗位职责：开发服务。"},
        {"job_id": "2", "title": "后端开发实习生", "text": "岗位职责：开发服务。"},
    ]
    html = """
      <a data-id="1" href="/campus/position/1/detail"><div class="positionItem-subTitle"><span>杭州</span><span>实习</span></div></a>
      <a data-id="2" href="/campus/position/2/detail"><div class="positionItem-subTitle"><span>上海</span><span>实习</span></div></a>
    """

    enriched = enrich_dynamic_records_from_html(html, records)
    ranked = sorted(
        enriched,
        key=lambda record: dynamic_record_fit_score(
            record, ["后端开发"], cities=["上海"], candidate_types=["校招", "实习"]
        ),
        reverse=True,
    )

    assert "工作地点：上海" in ranked[0]["text"]
    assert "招聘类型：实习" in ranked[0]["text"]
    assert ranked[0]["job_id"] == "2"


def test_official_api_ranking_applies_city_and_candidate_type_before_limit() -> None:
    results = [
        SearchResult(title="后端开发工程师", url="https://jobs.example.com/1", source_type="company_career", snippet="北京 社会招聘 3年以上"),
        SearchResult(title="后端开发工程师（实习）", url="https://jobs.example.com/2", source_type="company_career", snippet="上海 实习 本科在校生"),
        SearchResult(title="高级后端开发工程师", url="https://zhaopin.meituan.com/web/position/detail?id=3", source_type="company_career", snippet="上海 技术平台"),
    ]

    ranked = _rank_official_results(
        results, ["后端开发"], 10, cities=["上海"], candidate_types=["校招", "实习"]
    )

    assert [item.url for item in ranked] == ["https://jobs.example.com/2"]


def test_parser_does_not_treat_graduation_year_as_experience() -> None:
    parsed = parse_job_text(
        "后端开发实习生\n上海\n面向2027届毕业生（2026年9月毕业），本科在读，实习4个月。"
    )

    assert parsed.experience is None
    assert parsed.job_type == "实习生"


def test_company_career_dynamic_json_supports_huawei_field_names() -> None:
    payload = {"data": {"records": [{
        "jobId": "115054", "jobName": "AI算力调度专家",
        "jobDesc": "1、负责大规模分布式调度系统设计与实现。" * 5,
        "jobRequire": "熟悉分布式系统、调度算法和 Python。",
        "workPlace": "深圳",
    }]}}

    records = extract_dynamic_job_records(payload, "https://career.example.com/social-job-list")

    assert len(records) == 1
    assert records[0]["title"] == "AI算力调度专家"
    assert "熟悉分布式系统" in records[0]["text"]


def test_company_career_dynamic_json_supports_snake_case_fields() -> None:
    payload = {"data": {"items": [{
        "job_id": "M2084173325888331778", "job_title": "算法专家（游戏图形）",
        "job_desc": "岗位职责：负责移动端游戏渲染算法的技术洞察、规划与产品集成。" * 4,
        "job_location_list": [{"city": "上海", "location": "浦东新区"}],
    }]}}

    records = extract_dynamic_job_records(payload, "https://hr.example.com/jobs")

    assert len(records) == 1
    assert records[0]["job_id"] == "M2084173325888331778"
    assert "上海" in records[0]["text"]


def test_company_career_dynamic_json_rejects_generic_articles() -> None:
    payload = {"articles": [{
        "id": "story-1", "title": "员工故事",
        "description": "这是一篇很长的员工成长故事，并不是一个在招职位。" * 10,
    }]}

    assert extract_dynamic_job_records(payload, "https://jobs.example.com/") == []


def test_company_career_allows_only_career_subdomains_in_company_domain() -> None:
    entry = "https://www.acme.com/careers"

    assert allowed_company_url(entry, "https://jobs.acme.com/position/123456") is True
    assert allowed_company_url(entry, "https://talent.acme.com/jobs/123456") is True
    assert allowed_company_url(entry, "https://blog.acme.com/jobs/123456") is False
    assert allowed_company_url(entry, "https://jobs.acme-evil.com/position/123456") is False


def test_company_career_recognizes_localized_details_route_but_not_location_picker() -> None:
    from app.connectors.company_career import looks_like_job_link

    detail = "https://jobs.example.com/en-us/details/200675978/software-engineer"
    picker = f"{detail}/locationPicker"

    assert looks_like_job_link(detail, "Software Engineer", ["software"]) is True
    assert looks_like_job_link(picker, "Where we're hiring", ["software"]) is False
    electrical = "https://jobs.example.com/en-us/details/200675979/senior-electrical-engineer"
    assert looks_like_job_link(electrical, "Senior Electrical Engineer", ["software"]) is False
    language_switcher = "https://careers.example.com/fr/positions/?query=software"
    assert looks_like_job_link(language_switcher, "Français", ["software"]) is False


def test_company_career_renders_search_routes_even_when_shell_has_navigation() -> None:
    from app.connectors.company_career import _looks_like_listing_url

    assert _looks_like_listing_url("https://jobs.example.com/en/search?base_query=software") is True
    assert _looks_like_listing_url("https://jobs.example.com/job-list.html") is True


def test_company_career_uses_verified_inline_spa_job_card(monkeypatch) -> None:
    card_text = (
        "后端开发工程师-内容平台 深圳 正式 研发 - 后端 职位 ID：A172797 "
        "1、负责高并发服务架构设计与开发，保障核心业务稳定可靠； "
        "2、使用 Golang/Python 建设服务平台和数据处理能力； "
        "3、定位复杂线上问题并持续改进系统性能和工程质量； "
        "4、参与技术方案评审、代码审查以及服务可观测性体系建设。"
    )
    shell = RawFetchResult(
        title=card_text, text="招聘页面", source_url="https://jobs.example.com/position/7497815305357674770/detail",
        source_type="web_page", item_type="job_post", metadata={},
    )
    fake_fetch = AsyncMock(return_value=shell)
    monkeypatch.setattr("app.connectors.company_career.UrlConnector.fetch", fake_fetch)

    result = asyncio.run(CompanyCareerConnector().fetch(SourceRef(title=card_text, url=shell.source_url)))

    assert result.title == "后端开发工程师-内容平台"
    assert result.source_url == shell.source_url
    assert result.metadata["inline_listing"] is True
    assert "Python" in result.text


def test_company_career_rejects_filled_job_detail() -> None:
    from app.connectors.company_career import validate_job_detail

    text = (
        "Software Development Engineer. We're sorry, the job you are trying to apply for has been filled. "
        "Responsibilities and qualifications from the previous posting remain visible for reference. " * 3
    )
    result = RawFetchResult(
        title="Software Development Engineer", text=text,
        source_url="https://jobs.example.com/job/closed", source_type="company_career",
        item_type="job_post", metadata={},
    )

    with pytest.raises(ValueError):
        validate_job_detail(result, SourceRef(title=result.title, url=result.source_url))


def test_company_career_rejects_footer_responsibility_as_job_content() -> None:
    from app.connectors.company_career import has_verifiable_job_content

    template = (
        "Careers Newsroom Corporate responsibility Investor Relations Supply chain Trust Center "
        "Privacy Terms of Use Cookie preferences Adobe products and support links " * 8
    )

    assert has_verifiable_job_content(template) is False


def test_company_career_accepts_multilingual_job_sections() -> None:
    from app.connectors.company_career import has_verifiable_job_content

    portuguese = (
        "Pessoa Desenvolvedora de Software. Responsabilidades: colaborar em equipe ágil, escrever código e "
        "implementar novas funcionalidades. Requisitos: graduação em ciência da computação, experiência com "
        "Python e capacidade para resolver problemas complexos em sistemas distribuídos."
    )

    assert has_verifiable_job_content(portuguese) is True


def test_empty_company_career_discovery_is_not_completed(monkeypatch=None) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    async def no_results(self, query):
        return []

    if monkeypatch is not None:
        monkeypatch.setattr(CompanyCareerConnector, "search", no_results)
    else:
        CompanyCareerConnector.search = no_results

    task = create_company_career_task(
        CompanyCareerTaskRequest(
            name="Empty official career result",
            start_urls=["https://example.com/careers"],
            keywords=["backend"],
            rate_limit_seconds=0,
        )
    )

    assert task.found_count == 0
    assert task.status == "failed"
    assert task.errors == ["no verifiable job detail pages were discovered"]


def test_task_repository_lease_prevents_duplicate_worker_claims() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    task = create_url_batch_task(
        UrlBatchTaskRequest(name="lease test", urls=["https://example.com/jobs/1"]), auto_run=False
    )
    repository = SearchTaskRepository()

    assert repository.claim(task.id, "worker-a", lease_seconds=120) is True
    assert repository.claim(task.id, "worker-b", lease_seconds=120) is False
    assert repository.heartbeat(task.id, "worker-a", lease_seconds=120) is True
    repository.release(task.id, "worker-a")
    assert repository.claim(task.id, "worker-b", lease_seconds=120) is True


def test_url_collection_guardrail_rejects_private_addresses() -> None:
    for url in ("file:///etc/passwd", "http://127.0.0.1/admin", "http://169.254.169.254/latest/meta-data"):
        try:
            validate_public_http_url(url)
        except ValueError:
            continue
        raise AssertionError(f"expected URL to be rejected: {url}")


def test_web_fetch_import_preserves_html_snapshot_and_extracted_text() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    evidence = import_fetch_result(
        RawFetchResult(
            title="Acme Backend",
            text="Acme Backend Engineer Requirements Python",
            source_url="https://example.com/jobs/backend",
            source_type="company_career",
            item_type="job_post",
            metadata={"connector": "company_career"},
            raw_content="<html><body><h1>Acme Backend Engineer</h1><p>Requirements Python</p></body></html>",
            raw_content_type="html",
        )
    )

    raw = get_evidence_text(evidence.id, "raw")
    snapshot = get_evidence_text(evidence.id, "snapshot")

    assert raw.text == "Acme Backend Engineer Requirements Python"
    assert "<h1>Acme Backend Engineer</h1>" in snapshot.text
    assert snapshot.path.endswith(".html")
    conn = get_connection()
    try:
        row = conn.execute("SELECT original_path, raw_text_path FROM raw_artifacts WHERE id=?", (evidence.artifact_id,)).fetchone()
        original_path = Path(row["original_path"])
        raw_text_path = Path(row["raw_text_path"])
    finally:
        conn.close()
    delete_evidence(evidence.id)
    assert not original_path.exists()
    assert not raw_text_path.exists()
    assert not Path(snapshot.path).exists()


def test_search_plan_executes_public_discovery_into_evidence_and_job(monkeypatch) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()

    def fake_search(self, base_url, query, language, time_range):
        assert "Java 后端" in query
        assert "上海" in query
        assert "-外包" in query
        return {
            "results": [
                {
                    "title": "Acme Java Backend Engineer",
                    "url": "https://example.com/jobs/java-backend",
                    "content": "20-35k Shanghai",
                }
            ]
        }

    async def fake_fetch(self, ref):
        return RawFetchResult(
            title=ref.title,
            text="Acme Java Backend Engineer\n上海 20-35k\nRequirements: Java Spring Redis",
            source_url=ref.url,
            source_type="job_board",
            item_type="job_post",
            raw_content="<html><h1>Acme Java Backend Engineer</h1><p>Java Spring Redis</p></html>",
            raw_content_type="html",
        )

    monkeypatch.setattr(WebJobSearchConnector, "request_search", fake_search)
    monkeypatch.setattr(WebJobSearchConnector, "fetch", fake_fetch)
    target = upsert_target(
        JobSearchTargetUpsert(
            name="Java 上海", roles=["Java 后端"], cities=["上海"], salary_min_k=20,
            salary_max_k=35, experience="3-5年", exclude_keywords=["外包"],
        )
    )
    plan = create_plan(SearchPlanCreateRequest(target_id=target.id, search_base_url="http://127.0.0.1:8080"))

    completed = execute_plan(plan.id)

    assert completed.status == "completed"
    assert completed.steps[0].result_count == 1
    assert completed.steps[0].task_id
    jobs = list_jobs()
    assert len(jobs) == 1
    assert jobs[0].source_url == "https://example.com/jobs/java-backend"
    snapshot = get_evidence_text(jobs[0].evidence_item_id, "snapshot")
    assert snapshot.path.endswith(".html")


def test_browser_task_pair_claim_pause_resume_capture_and_complete() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    pairing = create_pairing("test extension", 7)
    assert get_pairing_status().state == "waiting_verification"
    pairing_id = authenticate_browser(pairing.token)
    connected = get_pairing_status()
    assert connected.state == "connected"
    assert connected.expires_at is None
    task = create_browser_task(
        BrowserTaskCreateRequest(
            platform="boss", mode="current_page", query={}, max_pages=1, max_jobs=1,
        )
    )

    claimed = claim_next_task(pairing_id)
    assert claimed is not None
    assert claimed.id == task.id
    assert claimed.status == "claimed"
    running = heartbeat_task(task.id, pairing_id, page_number=1, discovered_count=1)
    assert running.status == "running"
    paused = pause_task(task.id, pairing_id, "captcha_required", "请处理验证码", {})
    assert paused.status == "waiting_user"
    assert paused.requires_user_action is True

    resume_task(task.id)
    claimed_again = claim_next_task(pairing_id)
    assert claimed_again is not None and claimed_again.id == task.id
    capture = capture_job(
        task.id,
        pairing_id,
        BrowserCaptureRequest(
            source_url="https://www.zhipin.com/job_detail/abc123.html",
            title="Acme Java Backend Engineer",
            text="Acme Java Backend Engineer\nRequirements: Java Spring Redis",
            html="<html><body><h1>Acme Java Backend Engineer</h1></body></html>",
            platform_job_id="abc123",
            screenshot_data_url="data:image/png;base64,iVBORw0KGgo=",
        ),
    )
    completed = complete_task(task.id, pairing_id, "completed", "done")

    assert capture.evidence_item_id
    assert capture.job_post_id
    assert completed.status == "completed"
    assert completed.captured_count == 1
    assert len(completed.events) >= 6
    assert disconnect_pairing(pairing_id).disconnected is True
    assert get_pairing_status().state == "not_configured"
    conn = get_connection()
    try:
        screenshot_path = Path(conn.execute("SELECT screenshot_path FROM browser_captures WHERE id=?", (capture.id,)).fetchone()["screenshot_path"])
    finally:
        conn.close()
    assert screenshot_path.exists()
    delete_evidence(capture.evidence_item_id)
    assert not screenshot_path.exists()


def test_browser_capture_rejects_cross_platform_url() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    pairing = create_pairing("test extension", 7)
    pairing_id = authenticate_browser(pairing.token)
    task = create_browser_task(BrowserTaskCreateRequest(platform="boss", mode="current_page"))
    claim_next_task(pairing_id)

    try:
        capture_job(
            task.id,
            pairing_id,
            BrowserCaptureRequest(
                source_url="https://evil.example/jobs/1",
                title="Fake job",
                text="Fake job text",
                html="<html>fake</html>",
            ),
        )
    except ValueError as exc:
        assert "allowed boss domain" in str(exc)
    else:
        raise AssertionError("cross-platform capture URL should be rejected")


def test_search_plan_platform_step_creates_ready_browser_task() -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    target = upsert_target(JobSearchTargetUpsert(name="BOSS Java", roles=["Java 后端"], cities=["上海"]))
    plan = create_plan(
        SearchPlanCreateRequest(
            target_id=target.id,
            include_public_search=False,
            platform_modes=["search_url"],
            platform_connectors=["boss_browser"],
            platform_search_urls={"boss_browser": "https://www.zhipin.com/web/geek/job"},
        )
    )

    executed = execute_plan(plan.id)
    browser_tasks = list_browser_tasks()

    assert executed.status == "waiting_user"
    assert len(executed.steps) == 1
    assert len(browser_tasks) == 1
    assert browser_tasks[0].status == "ready"
    assert browser_tasks[0].platform == "boss"
    assert browser_tasks[0].query["source_url"] == "https://www.zhipin.com/web/geek/job"
    pairing = create_pairing("plan extension", 7)
    pairing_id = authenticate_browser(pairing.token)
    claimed = claim_next_task(pairing_id)
    assert claimed is not None
    complete_task(claimed.id, pairing_id, "completed", "done")
    assert get_plan(plan.id).status == "completed"


def test_provider_presets_cover_mainland_global_and_local_services() -> None:
    providers = {item["id"]: item for item in list_provider_presets()}

    for provider_id in {"deepseek", "qwen", "zhipu", "moonshot", "doubao", "qianfan", "hunyuan", "minimax"}:
        assert providers[provider_id]["region"] == "mainland"
        assert providers[provider_id]["api_format"] == "openai"
    assert providers["anthropic"]["api_format"] == "anthropic"
    assert providers["gemini"]["region"] == "global"
    assert providers["ollama"]["requires_api_key"] is False


def test_api_key_is_kept_out_of_sqlite_and_masked(monkeypatch) -> None:
    if TEST_DATA_DIR.exists():
        shutil.rmtree(TEST_DATA_DIR)
    init_db()
    monkeypatch.setattr(llm_secrets, "_keyring_module", lambda: None)
    monkeypatch.setattr("app.settings.model_settings.get_api_key", llm_secrets.get_api_key)
    monkeypatch.setattr("app.settings.model_settings.masked_api_key", llm_secrets.masked_api_key)
    monkeypatch.setattr("app.settings.model_settings.secret_storage_backend", llm_secrets.secret_storage_backend)
    monkeypatch.setattr("app.settings.model_settings.set_api_key", llm_secrets.set_api_key)

    updated = update_default_model_settings(ModelSettingsUpdate(
        provider="deepseek",
        base_url="https://api.deepseek.com",
        model="deepseek-v4-flash",
        embedding_model="local-hash-v1",
        api_key="sk-local-only-1234",
        allow_remote_resume=True,
    ))

    assert updated["api_key_configured"] is True
    assert updated["api_key_masked"] == "••••1234"
    assert updated["secret_storage"] == "protected_local_file"
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM model_settings WHERE id='default'").fetchone()
        assert "api_key" not in row.keys()
        assert "sk-local-only-1234" not in "|".join(str(value) for value in row)
    finally:
        conn.close()


def test_unified_model_client_handles_openai_and_anthropic_formats(monkeypatch) -> None:
    requests: list[tuple[str, dict, dict]] = []

    def fake_post(url, payload, headers, timeout):
        requests.append((url, payload, headers))
        if "anthropic" in url:
            return {"content": [{"type": "text", "text": "OK"}]}
        return {"choices": [{"message": {"content": "OK"}}]}

    monkeypatch.setattr(llm_client, "_post", fake_post)
    deepseek_reply = llm_client.chat_completion(
        ModelConnection("deepseek", "https://api.deepseek.com", "deepseek-v4-flash", "secret"),
        [{"role": "user", "content": "test"}],
    )
    anthropic_reply = llm_client.chat_completion(
        ModelConnection("anthropic", "https://api.anthropic.com", "claude-sonnet-4-5", "secret"),
        [{"role": "system", "content": "system"}, {"role": "user", "content": "test"}],
    )

    assert deepseek_reply == "OK"
    assert anthropic_reply == "OK"
    assert requests[0][0] == "https://api.deepseek.com/chat/completions"
    assert requests[0][2]["Authorization"] == "Bearer secret"
    assert requests[1][0] == "https://api.anthropic.com/v1/messages"
    assert requests[1][2]["x-api-key"] == "secret"
