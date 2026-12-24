"""Offline regression cases. All browser responses are local fixtures."""
import asyncio
from types import SimpleNamespace

import pytest
from playwright.async_api import async_playwright, Error as BrowserError

from app.connectors.company_career import allowed_company_url, remove_fragment
from app.connectors.industry_portal import listing_row, browser_options
from app.jobs.application_links import gate, inspect_page, stable_url, vacancy_id
from app.search_agent.industries import PORTALS


def test_portal_urls_keep_vacancy_identity():
    row = listing_row(PORTALS["联影医疗"], {
        "JobAdId": 123, "Id": "1df07401-cdd8-467a-b8eb-6a56614e64c9", "JobAdName": "AI 应用工程师",
    })
    assert vacancy_id(row.url) == "1df07401-cdd8-467a-b8eb-6a56614e64c9"
    assert allowed_company_url("https://www.united-imaging.com/zh-cn/careers", row.url)
    assert not allowed_company_url(PORTALS["迈瑞医疗"], row.url)
    assert vacancy_id(PORTALS["蔚来"] + "/123456/detail") == "123456"
    url = "https://careers.example.org/#/jobs/detail?jobId=12345&token=secret"
    assert remove_fragment(url) == url
    assert vacancy_id(stable_url(url)) == "12345" and "secret" not in stable_url(url)
    assert remove_fragment("https://x.org/job/123#about") == "https://x.org/job/123"
    assert not stable_url("https://x.org/oauth?token=foo")
    assert not stable_url("http://x.org/job/123")
    assert gate("当前职位已停止招聘，去看看其他机会吧", "")[0] == "closed"
    assert gate("一键投递", "")[0] == "manual"
    assert gate("获取验证码", "")[0] == "login_required"


def test_anonymous_application_and_local_only_submission():
    async def run():
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(**browser_options())
            except BrowserError as exc:
                if "Executable doesn't exist" in str(exc):
                    pytest.skip("Chromium is not installed")
                raise
            context = await browser.new_context(service_workers="block")
            page = await context.new_page()
            job = SimpleNamespace(title="AI开发实习生", company_name_raw="蔚来",
                                  source_url=PORTALS["蔚来"] + "/12345/detail", external_job_id="12345")
            heading = "<h1>AI开发实习生</h1>" + "负责大模型应用开发。" * 18
            form = """<form onsubmit="event.preventDefault();window.attempts++;
                document.querySelector('output').textContent=window.attempts===1?'提交失败':'提交成功'">
                姓名<input name="name" required>邮箱<input name="email" type="email" required>
                简历<textarea required></textarea><button type="submit">提交</button></form>
                <output></output><script>window.attempts=0</script>"""
            html = heading + form
            requests = []
            async def respond(route):
                requests.append(route.request.method)
                await route.fulfill(content_type="text/html; charset=utf-8", body=html)
            await context.route("**/*", respond)
            # No live network, and no waiting for real-world hydration.
            async def skip_wait(ms):
                await asyncio.sleep(0.02)
            page.wait_for_timeout = skip_wait
            check = await inspect_page(page, job)
            assert check.status == "verified" and not check.clicked
            assert await page.evaluate("window.attempts") == 0
            submit = page.get_by_text("提交", exact=True)
            await submit.click()
            assert await page.evaluate("window.attempts") == 0
            await page.fill('[name=name]', "本地测试")
            await page.fill('[name=email]', "test@example.invalid")
            await page.fill('textarea', "模拟文本")
            await submit.click()
            assert await page.inner_text("output") == "提交失败"
            await submit.click()
            assert await page.inner_text("output") == "提交成功"
            for content, expected in [
                ("申请截止日期：2020-01-31" + form, "closed"),
                ("<button>已投递</button>" + form, "manual"),
                ("<form>姓名<input>简历<textarea hidden></textarea></form>", "manual"),
                ("<button disabled>申请职位</button>", "manual"),
                ("<form><button>投递简历</button></form>", "manual"),
                ("<button>一键投递</button>", "manual"),
                ("<button onclick=\"this.innerText='获取验证码'\">立即申请</button>", "login_required"),
                ("<button onclick=\"history.replaceState({},'', '/jobs/99999');"
                 "document.querySelector('section').hidden=false\">投递</button><section hidden>" + form + "</section>", "manual"),
            ]:
                html = heading + content
                result = await inspect_page(page, job)
                assert result.status == expected, result
            assert set(requests) == {"GET"}
            await browser.close()
    asyncio.run(run())


def test_ai_portal_terms_locations_and_ranking():
    from app.connectors.industry_portal import location_matches, search_terms
    from app.jobs.relevance import ai_role_evidence
    from app.search_agent.industries import AI_ROLES
    terms = search_terms(AI_ROLES, beisen=False)
    assert {"RAG", "LLM", "智能体", "Agent", "评测", "测试开发"} <= set(terms)
    assert search_terms(["Java", "Python"], beisen=True) == ["Java", "Python"]
    job = listing_row(PORTALS["它石智航"], {
        "id": "123456", "title": "对接上海团队的开发实习生",
        "city_list": [{"name": "苏州"}], "requirement": "可到上海出差",
    })
    assert location_matches(job, ["苏州市"]) and not location_matches(job, ["上海"])
    assert ai_role_evidence("模型测试开发", "岗位职责：建设评测集", AI_ROLES)
    assert not ai_role_evidence("后台工程师", "岗位职责：开发 storage 存储服务", AI_ROLES)
    assert not ai_role_evidence("Retail 测试开发", "岗位职责：测试门店系统", AI_ROLES)
    direct = ai_role_evidence("RAG开发实习生", "岗位职责：开发检索增强生成系统", AI_ROLES)
    adjacent = ai_role_evidence("Agent算法工程师", "岗位职责：大模型后训练和强化学习算法", AI_ROLES)
    assert direct[0] > adjacent[0]
