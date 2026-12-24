from __future__ import annotations

import asyncio
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.api.routes.jobs import list_job_posts
from app.connectors.career_browser_worker import prioritize_records
from app.connectors.company_career import dynamic_record_in_scope, dynamic_record_matches
from app.db import session
from app.db.init_db import init_db
from app.jobs.parser import extract_skills, parse_job_text
from app.jobs.recommendations import list_recommendations
from app.jobs.service import list_jobs
from app.rag.answer import evidence_search_answer
from app.rag.retriever import lexical_retrieve, lexical_score, tokenize
from app.schemas.search_agent import JobSearchTargetUpsert
from app.search_agent.service import upsert_target


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(session, "ensure_data_dirs", lambda: None)
    init_db()
    with closing(session.get_connection()) as db:
        db.execute("INSERT INTO sources(id,type,name,created_at,updated_at) VALUES ('s','test','test','test','test')")
        db.execute("""INSERT INTO raw_artifacts(id,source_id,artifact_type,content_hash,imported_at,collected_at,original_path,raw_text_path)
                      VALUES ('a','s','text','test','test','test','test','test')""")
        db.commit()
        yield db


def add_text(db, key, title, text, kind="interview_exp"):
    db.execute("""INSERT INTO evidence_items(id,artifact_id,item_type,title,body_text,created_at)
                  VALUES (?,'a',?,?,?,'test')""", (key, kind, title, text))
    db.execute("INSERT INTO evidence_chunks(id,evidence_item_id,chunk_index,text) VALUES (?,?,0,?)", (key, key, text))
    db.commit()


def add_job(db, key, title, text, seen=None):
    add_text(db, key, title, text, "job_post")
    db.execute("""INSERT INTO job_posts(id,evidence_item_id,title,city,description,first_seen_at,last_seen_at,content_hash)
                  VALUES (?,?,?,'北京',?,'2020-01-01',?,'test')""",
               (key, key, title, text, seen or datetime.now(timezone.utc).isoformat()))
    db.commit()


def test_explicit_fields_beat_team_mentions_and_technical_terms_have_boundaries():
    parsed = parse_job_text("工程师\n工作地点：上海、杭州 招聘类型：社会招聘 岗位职责：与北京团队合作，实习经历优先。")
    assert parsed.city == "上海、杭州"
    assert parsed.job_type == "社会招聘"
    assert set(extract_skills("JavaScript Django MySQL storage")) == {"JavaScript", "Django", "MySQL"}
    assert {"Go", "C++", "Java"} <= set(extract_skills("熟悉Golang、C++和Java。"))
    assert not dynamic_record_in_scope({"text": parsed.description}, ["北京"])
    assert not dynamic_record_in_scope({"text": parsed.description}, ["上海"], ["实习"])
    assert dynamic_record_matches({"title": "服务端研发实习生"}, ["后端开发"])
    assert not dynamic_record_matches({"title": "JavaScript工程师"}, ["Java"])


def test_worker_applies_budget_after_city_type_and_role_priority():
    records = [
        {"title": "算法工程师", "text": "工作地点：上海 招聘类型：校招"},
        {"title": "后端开发", "text": "工作地点：上海 招聘类型：社招 实习经历加分"},
        {"title": "后端开发", "text": "工作地点：北京 招聘类型：校招"},
        {"title": "服务端研发工程师", "text": "工作地点：上海 招聘类型：校招"},
    ]
    assert prioritize_records(records, ["后端开发"], ["上海"], ["校招"], 1) == [records[-1]]


def test_modes_and_all_required_terms(database):
    text = "工作地点：上海 招聘类型：校园招聘 岗位职责：与后端开发团队合作，熟悉 Java、Redis，实习经验优先。"
    add_job(database, "core", "服务端研发工程师", text)
    add_job(database, "alias", "全栈开发", text)
    add_job(database, "mention", "测试工程师", text)
    add_job(database, "missing", "后端开发", text.replace("Java", "JavaScript"))
    add_job(database, "social", "后端开发", text.replace("校园招聘", "社会招聘"))
    add_job(database, "intern", "后端开发", text.replace("校园招聘", "日常实习"))
    add_job(database, "old", "后端开发", text, "2020-01-01")

    def result(mode):
        target = upsert_target(JobSearchTargetUpsert(
            name=mode, roles=["后端开发"], cities=["上海"], candidate_types=["校招"], job_type="全职",
            locked_keywords=["Java", "Redis"], role_aliases=["全栈开发"], search_mode=mode,
        ))
        return list_recommendations(target.id, include_stale=True)

    strict = result("strict")
    assert [item.job.id for item in strict.items] == ["core"]
    assert strict.exclusion_counts == {"candidate_type_mismatch": 2, "missing_required_keyword": 1, "stale": 1}
    assert [item.job.id for item in strict.stale_items] == ["old"]
    assert [item.job.id for item in result("balanced").items] == ["core", "alias"]
    assert [item.job.id for item in result("explore").items] == ["core", "alias", "mention"]
    assert "missing" not in {job.id for job in list_jobs(query="Java Redis", city="上海")}


def test_limit_is_applied_after_ranking(database):
    target = upsert_target(JobSearchTargetUpsert(name="后端", roles=["后端开发"]))
    add_job(database, "best", "后端开发", "核心岗位负责系统的服务端设计和维护。" * 4)
    database.executemany("""INSERT INTO job_posts(id,evidence_item_id,title,description,first_seen_at,last_seen_at,content_hash)
                            VALUES (?,'best','销售顾问',?,'2021-01-01','2021-01-01','test')""",
                         [(str(i), "与后端开发合作，完成销售任务。" * 5) for i in range(501)])
    database.commit()
    assert list_recommendations(target.id, limit=1).items[0].job.id == "best"
    assert list_jobs(query="后端开发", limit=1, sort="relevance")[0].id == "best"


def test_library_pagination_uses_ranked_order_and_corrected_cities(database):
    for key in ("a", "b", "c"):
        add_job(database, key, "后端开发" if key == "c" else "测试开发", "工作地点：上海，负责后端开发。")
    first = list_job_posts(limit=2, offset=0, q="后端开发", city="上海", sort="relevance")
    second = list_job_posts(limit=2, offset=2, q="后端开发", city="上海", sort="relevance")
    assert [job.id for job in first.items] == ["c", "a"]
    assert [job.id for job in second.items] == ["b"]
    assert first.has_more and not second.has_more
    assert list_job_posts(limit=1, offset=2).items[0].id == "c"


def test_mixed_query_ranks_full_evidence_and_centers_excerpt(database):
    assert {"node.js", "c++", "c#", "redis"} <= tokenize("Node.js C++ C# Redis.")
    assert lexical_score("Java", "JavaScript") == 0
    assert lexical_score("如何实现缓存一致性", "如何选择职业方向") == 0
    add_text(database, "short", "面试", "Redis")
    add_text(database, "full", "后端面经", "项目背景。" * 100 + "我被问到 Redis 缓存一致性和双写的问题。")
    add_text(database, "noise", "无关资料", "缓存相关面试")
    add_text(database, "private", "Redis 缓存一致性", "Redis 缓存一致性", "resume")
    result = evidence_search_answer("Redis 缓存一致性", interviews_only=True)
    assert result["citations"][0]["evidence_item_id"] == "full"
    assert "双写" in result["answer"]
    assert not {"noise", "private"} & {item["evidence_item_id"] for item in result["citations"]}
    assert lexical_retrieve("Redis 缓存一致性")[0].citation.evidence_item_id == "private"


def test_readonly_connection_cannot_write(database, monkeypatch):
    monkeypatch.setenv("LOCAL_JOB_AGENT_DB_READ_ONLY", "1")
    with closing(session.get_connection()) as db:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("CREATE TABLE unexpected(id TEXT)")


def test_stdio_tools_only_expose_expected_content(database, tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    add_text(database, "private", "Resume", "Redis private information", "resume")
    add_text(database, "debrief", "Personal notes", "Redis private notes", "interview_debrief")
    add_text(database, "public", "面经", "Redis 缓存")
    add_job(database, "job", "后端开发", "后端开发要求熟悉 Redis。" * 300)
    target = upsert_target(JobSearchTargetUpsert(name="测试", roles=["后端开发"]))

    async def check():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "app.mcp_server"], cwd=str(Path(__file__).parents[1]),
            env={"LOCAL_JOB_AGENT_DATA_DIR": str(tmp_path)},
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert all(tool.annotations.readOnlyHint for tool in tools)
            assert {tool.name for tool in tools} == {
                "search_jobs", "list_directions", "recommend_jobs", "job_detail", "search_interviews",
            }
            assert (await client.call_tool("search_jobs", {"query": "Redis", "limit": 21})).isError
            assert (await client.call_tool("job_detail", {"job_id": "private"})).isError
            result = await client.call_tool("search_interviews", {"query": "Redis"})
            assert [row["evidence_id"] for row in result.structuredContent["result"]] == ["public"]
            detail = (await client.call_tool("job_detail", {"job_id": "job"})).structuredContent
            assert detail["next_offset"] == len(detail["description"]) == 3000
            result = await client.call_tool("recommend_jobs", {"target_id": target.id})
            assert result.structuredContent["items"] == []
            result = await client.call_tool("recommend_jobs", {"target_id": target.id, "verified_only": False})
            assert result.structuredContent["items"][0]["id"] == "job"

    asyncio.run(check())


def test_check_expiry_cache_and_report_wins_over_delayed_browser(database):
    from app.jobs.verification import request_check, save_result, report_broken, Check
    from app.jobs.service import get_job
    add_job(database, "check", "后端开发", "参与后端开发与维护" * 15)
    target = upsert_target(JobSearchTargetUpsert(name="测试", roles=["后端开发"]))
    url = "https://example.com/job/123"
    token = request_check("check")
    assert token and request_check("check", force=True) is None
    result = Check("verified", "已见表单", url, url)
    save_result("check", token, result)
    assert request_check("check") is None
    assert list_recommendations(target.id, verified_only=True).items[0].job.apply_url == url
    database.execute("UPDATE job_posts SET verified_at='2020-01-01T00:00:00+00:00'")
    database.commit()
    assert get_job("check").apply_url is None
    assert not list_recommendations(target.id, verified_only=True).items
    assert list_jobs(application_status="pending")[0].application_status == "unchecked"
    token = request_check("check")
    report_broken("check")
    save_result("check", token, result)
    assert get_job("check").application_status == "broken"
    assert not list_recommendations(target.id).items
    assert list_jobs(application_status="invalid")[0].apply_url is None


def test_industry_discovery_default_budget_and_eligibility(database):
    from app.search_agent.industries import SECTORS, AI_ROLES, PORTALS
    from app.search_agent.service import discover_companies, CompanyDiscoveryRequest, get_plan
    from app.jobs.verification import request_check, save_result, Check
    target = upsert_target(JobSearchTargetUpsert(
        name="上海校招", roles=AI_ROLES, industries=list(SECTORS), cities=["上海"],
        candidate_types=["校招", "实习"], education="硕士", exclude_keywords=["外包"],
    ))
    discovery = discover_companies(CompanyDiscoveryRequest(target_id=target.id, execute_immediately=False))
    assert not discovery.ai_enhanced
    assert {c.name for c in discovery.companies} == set().union(*SECTORS.values())
    assert {"启元机器人", "合合信息", "千寻智能", "普源精电", "安克创新"} <= set(PORTALS)
    assert len(get_plan(discovery.plan_id).steps) == len(PORTALS)
    for key, title, detail in [
        ("agent", "AI Agent算法实习生", "参与智能体开发"),
        ("testing", "测试开发实习生", "负责 Agent 专项测试和自动化测试开发"),
        ("qa", "测试开发实习生", "测试后台系统\n任职要求：熟悉 AI Agent"),
        ("product", "AI Agent 产品经理实习生", "负责智能体开发需求"),
        ("other", "AI Agent开发实习生", "参与外包项目"),
    ]:
        add_job(database, key, title, "岗位职责：" + detail + "。负责搭建自动化系统。" * 7)
        database.execute("UPDATE job_posts SET company_name_raw='蔚来', city='上海' WHERE id=?", (key,))
        database.commit()
        save_result(key, request_check(key), Check("login_required", "登录后继续"))
    assert not list_recommendations(target.id, verified_only=True).items
    result = list_job_posts(limit=1, offset=0, application_status="login_required", target_id=target.id)
    assert result.has_more and result.items[0].id == "agent"
    assert list_job_posts(limit=1, offset=1, application_status="login_required", target_id=target.id).items[0].id == "testing"
    assert parse_job_text("实习生\n要求在读本科、硕士或博士").education == "本科"
    assert parse_job_text("校招\n硕士或博士在读").education == "硕士"
    assert parse_job_text("校招\n博士学历").education == "博士"


def test_first_daily_run_builds_only_the_selected_industry_portals(database):
    from app.search_agent.service import create_daily_search_run, DailySearchRunCreateRequest, get_plan
    from app.search_agent.industries import AI_ROLES
    target = upsert_target(JobSearchTargetUpsert(name="医疗器械校招", roles=AI_ROLES, industries=["医疗器械"]))
    run = create_daily_search_run(DailySearchRunCreateRequest(
        target_id=target.id, include_public_search=False, include_platform_search=False,
    ))
    assert {s.query["company_name"] for s in get_plan(run.plan_id).steps} == {"联影医疗", "迈瑞医疗", "巨鲨医疗"}
    assert database.execute("SELECT count(*) FROM search_plans").fetchone()[0] == 1


def test_mcp_recommendation_pagination(database):
    pytest.importorskip("mcp")
    from app.mcp_server import recommend_jobs
    target = upsert_target(JobSearchTargetUpsert(name="开发", roles=["后端开发"]))
    for i in range(21):
        add_job(database, f"page-{i}", "后端开发", "后端开发维护服务端与缓存。" * 6)
    first = recommend_jobs(target.id, limit=20, verified_only=False)
    second = recommend_jobs(target.id, limit=20, verified_only=False, offset=first["next_offset"])
    assert first["next_offset"] == 20 and second["next_offset"] is None
    assert len({i["id"] for i in first["items"] + second["items"]}) == 21


def test_graduate_portals_and_internship_precedence():
    from app.connectors.company_career import preferred_search_urls
    from app.connectors.industry_portal import campus_listing, listing_row
    from app.search_agent.industries import INTERNSHIP_PORTALS, PORTALS

    for name, intern in INTERNSHIP_PORTALS.items():
        campus = PORTALS[name]
        assert preferred_search_urls([intern], [], ["校招"]) == [campus]
        assert preferred_search_urls([campus], [], ["实习"]) == [intern]
        assert preferred_search_urls([campus], [], ["校招", "实习"]) == [campus, intern]

    def make(title="开发工程师", project="", kind="正式", parent="校招"):
        return listing_row(PORTALS["Momenta"], {
            "title": title, "id": "123456", "requirement": "有实习经历优先",
            "job_subject": {"name": {"zh_cn": project}},
            "recruit_type": {"name": kind, "parent": {"name": parent}},
        })

    assert campus_listing(make())
    assert campus_listing(make(project="2027 届校园招聘", parent=None))
    assert not campus_listing(make(project="Mstar计划", parent=None))
    assert not campus_listing(make(project="日常实习生"))
    assert not campus_listing(make(title="校招-算法实习生"))
    assert not campus_listing(make(kind="实习"))
    assert not campus_listing(make(parent="社招"))


def test_campus_cohort_and_role_precision():
    from app.jobs.fields import conflicting_cohort
    from app.jobs.relevance import ai_role_evidence
    from app.search_agent.industries import AI_ROLES

    text = "任职要求：2025-2026届应届本科及以上学历"
    assert conflicting_cohort("2027届校招-Agent开发工程师", text)
    assert not conflicting_cohort("26届校招", text)
    assert ai_role_evidence("校招-Agent应用开发工程师（销售运营）", "开发业务助手", AI_ROLES)
    assert ai_role_evidence("AI软件研发工程师", "参与构建基于大语言模型的 AI Agent", AI_ROLES)
    assert not ai_role_evidence("Agent销售工程师", "负责开发企业客户", AI_ROLES)
    assert not ai_role_evidence("功能开发工程师", "负责开发智能体验系统", AI_ROLES)


@pytest.mark.parametrize("text,types,job_type,excluded", [
    ("把投递方向里的实习去掉吧，主要还是看校招", ["校招"], None, []),
    ("只看上海校招，不要实习，排除外包", ["校招"], None, ["外包"]),
    ("不要实习，排除外包", ["校招", "社招"], None, ["外包"]),
    ("排除实习和社招，只看校招", ["校招"], None, []),
    ("只找实习", ["实习"], "实习", []),
    ("校招和实习都可以", ["校招", "实习"], None, []),
])
def test_local_candidate_constraints(text, types, job_type, excluded):
    from app.search_agent.intent import _local_intent
    result = _local_intent(text)
    assert result["candidate_types"] == types
    assert result["job_type"] == job_type
    assert result["exclude_keywords"] == excluded


def test_explicit_preferences_survive_model_and_save(database, monkeypatch):
    from app.search_agent import intent
    from app.search_agent.service import get_target
    monkeypatch.setattr(intent, "ensure_default_model_settings", lambda: {"provider": "test", "allow_remote_evidence": True})
    from types import SimpleNamespace
    monkeypatch.setattr(intent, "get_provider_preset", lambda _: SimpleNamespace(region="local", requires_api_key=False))
    monkeypatch.setattr(intent, "get_api_key", lambda _: None)
    monkeypatch.setattr(intent, "_request_ai_intent", lambda *_: {
        "candidate_types": ["实习", "社招"], "candidate_type": "实习", "job_type": "实习",
        "exclude_keywords": ["实习"], "company_sizes": ["10000人以上"], "summary": "只找大厂实习",
    })
    text = "上海后端开发，只看校招，不要实习，排除外包。小公司你也可以看看，不一定非要大公司"
    parsed = intent.analyze_search_intent(intent.SearchIntentRequest(text=text))
    assert parsed.ai_enhanced and parsed.candidate_types == ["校招"]
    assert parsed.company_sizes == [] and parsed.job_type is None
    assert parsed.exclude_keywords == ["外包"] and "实习" not in parsed.summary
    saved = upsert_target(JobSearchTargetUpsert(name="偏好回放", **parsed.model_dump()))
    assert get_target(saved.id).candidate_types == ["校招"]


def test_replayed_campus_fields_eligibility_and_legacy_status(database):
    from app.mcp_server import job_detail
    from app.search_agent.intent import _local_intent
    prefs = _local_intent("上海后端开发，只看校招，不要实习，排除外包")
    target = upsert_target(JobSearchTargetUpsert(name="校招", **(prefs | {"experiences": ["应届生"]})))
    # Reduced from e02, m01, c31, m13, c26, c01, t05 and c34. The two sets overlap.
    cases = [
        ("普源精电", "2027届", "课程设计、竞赛、实习、开源项目均可"),
        ("英科再生", "27届校招", "有相关实习或项目经验者优先"),
        ("安克创新", "校招", "课程项目/竞赛/实习经历均可"),
        ("懂车帝", "2027届校招", "相关实习经历者优先"),
        ("中科创达", "2027届校招", "实际科研或实习经验"),
        ("智元机器人", "校招", "应用开发经验（实习 / 竞赛 / 个人项目）"),
        ("Momenta", "2027届", "开源项目或相关实习经历者优先"),
        ("联影医疗", "校园招聘", "数据处理项目/实习经历"),
    ]
    def insert(key, title, extra):
        text = f"{title}\n工作地点：上海\n岗位职责：维护后端系统，开发新业务能力。\n任职要求：{extra}"
        add_job(database, key, title, text)
        parsed = parse_job_text(text)
        database.execute("UPDATE job_posts SET job_type='实习',experience=? WHERE id=?", (parsed.experience, key))
        database.commit()
        return parsed
    for name, channel, req in cases:
        assert insert(name, f"后端开发（{channel}）", req).job_type in ("校招", "校园招聘")
    insert("social", "社招后端开发", "应届生不适用")
    insert("intern", "校招后端开发", "招聘项目：日常实习生")
    insert("years", "校招后端开发", "要求2 年及以上相关工作经验")
    insert("wrong", "2027届后端开发", "2025-2026届应届生")
    result = list_recommendations(target.id)
    assert {i.job.id for i in result.items} == {name for name, *_ in cases}
    assert result.exclusion_counts == {"candidate_type_mismatch": 3, "experience_mismatch": 1}
    for row in list_job_posts(limit=30, offset=0).items:
        detail = job_detail(row.id)
        assert detail["candidate_channel"] == row.candidate_channel
        assert detail["job_type"] == row.job_type
    assert job_detail("intern")["candidate_channel"] == "internship"
    assert job_detail("wrong")["type_evidence"]
    database.execute("UPDATE job_posts SET review_status='shortlisted' WHERE id='普源精电'")
    database.commit()
    assert list_jobs(company=None, review_status="shortlisted")[0].job_type == "校招"
    assert database.execute("SELECT job_type FROM job_posts WHERE id='普源精电'").fetchone()[0] == "实习"


def test_incremental_refresh_tracks_changes_and_preserves_user_data(database, monkeypatch, tmp_path):
    from app.connectors.company_career import CompanyCareerConnector
    from app.connectors.industry_portal import listing_row
    from app.jobs.service import list_job_versions
    from app.jobs.verification import Check, request_check, save_result
    from app.search_agent import service
    from app.search_agent.industries import PORTALS
    from app.storage import file_store

    monkeypatch.setattr(file_store, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(file_store, "SNAPSHOTS_DIR", tmp_path)
    target = upsert_target(JobSearchTargetUpsert(
        name="校招", roles=["后端开发"], industries=["具身智能"], cities=["上海", "北京"], candidate_types=["校招"],
    ))
    companies = service.discover_companies(service.CompanyDiscoveryRequest(target_id=target.id), build_plan=False)
    company = next(c for c in companies.companies if c.name == "启元机器人")
    portal = PORTALS[company.name]

    def refresh(city, *, entry=portal, tracking="", repeat=False):
        row = listing_row(entry, {
            "title": "后端开发工程师", "id": "7675261940020644134", "city_list": [{"name": city}],
            "recruit_type": {"name": "校招"}, "description": "参与平台核心功能研发，负责高可用服务搭建和接口设计。" * 5,
            "requirement": "计算机相关专业本科及以上，有实习经验优先。",
        })
        from dataclasses import replace
        async def fake_search(self, query):
            found = [replace(row, url=row.url + tracking)]
            return found + [row] if repeat else found
        monkeypatch.setattr(CompanyCareerConnector, "search", fake_search)
        plan = service.create_plan(service.SearchPlanCreateRequest(
            target_id=target.id, company_ids=[company.id], include_public_search=False,
            refresh_existing=False, rate_limit_seconds=0.2,
        ))
        service.repo.execute("UPDATE search_plans SET status='running' WHERE id=?", (plan.id,))
        service._execute_step(plan.id, plan.steps[0])
        step = service.get_plan(plan.id).steps[0]
        assert step.status == "completed", step.error
        assert len(list_jobs()) == 1
        return list_jobs()[0]

    job = refresh("上海")
    database.execute("UPDATE job_posts SET review_status='shortlisted' WHERE id=?", (job.id,))
    database.execute("INSERT INTO applications(id,job_post_id,status,created_at,updated_at) VALUES('one',?,'applied','x','x')", (job.id,))
    database.commit()
    save_result(job.id, request_check(job.id), Check("verified", "已见表单", job.source_url, job.source_url))
    assert refresh("上海").application_status == "verified"
    changed = refresh("北京")
    assert changed.id == job.id and changed.city == "北京" and changed.application_status == "unchecked"
    assert list_jobs(city="上海") == [] and list_jobs(city="北京")[0].id == job.id
    save_result(job.id, request_check(job.id), Check("verified", "已见表单", job.source_url, job.source_url))
    assert refresh("北京", tracking="?utm_source=test", repeat=True).application_status == "verified"
    moved = refresh("北京", entry=portal.replace("campusrecruitment", "campus"))
    assert moved.id == job.id and moved.application_status == "unchecked" and not moved.apply_url
    assert len(list_job_versions(job.id)) == 2
    assert moved.review_status == "shortlisted"
    assert database.execute("SELECT status FROM applications WHERE job_post_id=?", (job.id,)).fetchone()[0] == "applied"


def test_status_groups_count_before_pagination_after_qualification(database):
    from app.mcp_server import recommend_jobs
    target = upsert_target(JobSearchTargetUpsert(name="后端", roles=["后端开发"], cities=["北京"]))
    assert recommend_jobs(target.id)["empty_reason"] == "empty_library"
    add_job(database, "unrelated", "前端岗位", "负责前端组件" * 15)
    assert recommend_jobs(target.id)["empty_reason"] == "no_match"
    for key, status in [("a", "login_required"), ("b", "login_required"), ("c", "closed"),
                        ("d", "verified"), ("e", "manual"), ("old", "login_required")]:
        add_job(database, key, "后端开发", "开发后端功能" * 15, "2020-01-01" if key == "old" else None)
        database.execute("UPDATE job_posts SET application_status=?,verified_at='2020-01-01',apply_url='https://example.org/job/123' WHERE id=?", (status, key))
    database.commit()
    summary = recommend_jobs(target.id)
    assert summary["items"] == [] and summary["empty_reason"] == "no_verified"
    assert summary["qualified_count"] == 6 and summary["current_count"] == 4
    assert summary["status_counts"] == {"pending": 2, "login_required": 2, "invalid": 1, "stale": 1, "verified": 0}
    assert summary["excluded_from_current"]["login_required"] == 2
    for group, expected in {"login_required": {"a", "b"}, "pending": {"d", "e"}, "invalid": {"c"}, "stale": {"old"}}.items():
        ids = []
        for offset in range(len(expected)):
            mc = recommend_jobs(target.id, status=group, limit=1, offset=offset)
            page = list_job_posts(limit=1, offset=offset, target_id=target.id, application_status=group)
            assert mc["items"][0]["id"] == page.items[0].id
            assert bool(mc["next_offset"]) == page.has_more
            ids.append(page.items[0].id)
        assert set(ids) == expected


def test_personal_confirmation_does_not_promote_or_submit(database):
    from app.api.routes.jobs import job_confirmation
    from app.schemas.jobs import PersonalConfirmation
    from app.jobs.verification import Check, request_check, save_result
    from app.jobs.service import get_job

    add_job(database, "personal", "后端开发", "后台开发测试" * 12)
    save_result("personal", request_check("personal"), Check("login_required", "需要登录"))
    item = job_confirmation("personal", PersonalConfirmation(status="form_seen"))
    assert item.personal_status == "form_seen" and item.personal_checked_at
    assert item.application_status == "login_required" and not item.apply_url
    job_confirmation("personal", PersonalConfirmation(status="applied"))
    save_result("personal", request_check("personal", True), Check("closed", "已下线"))
    assert get_job("personal").personal_status == "applied"
    assert not database.execute("SELECT id FROM applications").fetchall()
    assert job_confirmation("personal", PersonalConfirmation(status=None)).personal_checked_at is None
