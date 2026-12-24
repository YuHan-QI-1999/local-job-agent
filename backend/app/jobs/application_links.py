"""Anonymous read-only application checks. Only navigate from a positively identified vacancy."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from urllib.parse import parse_qsl, urlsplit, urlunsplit, urlencode

from playwright.async_api import async_playwright, Error as BrowserError

from app.search_agent.industries import PORTAL_COMPANY

CLOSED = re.compile(r"(?:职位|岗位|招聘|投递)(?:已|已经)?(?:下线|停止招聘|结束|关闭|过期|已满)|不再接受申请|no longer (?:accepting|available)|position (?:has been )?(?:filled|closed)|job expired", re.I)
GATE = re.compile(r"获取验证码|登录后投递|手机号登录|请先登录|扫码登录|登录后申请|sign in to apply", re.I)
CAUTION = re.compile(r"滑块验证|安全验证|人机验证|操作频繁|访问异常|captcha|一键(?:投递|申请)|快速投递|one.click apply", re.I)
APPLY = re.compile(r"^(?:投递|投递简历|立即投递|申请职位|申请岗位|立即申请|Apply(?: now| for this job)?)$", re.I)
ID_KEYS = {"jobadid", "positionid", "jobid", "job_id", "postid", "jobunionid", "gh_jid"}
CONTROL_HOSTS = {"job-boards.greenhouse.io", "jobs.smartrecruiters.com"}
SAFE_QUERY = ID_KEYS | {"datasource", "recruittype", "type", "id", "channel"}


def vacancy_id(url: str | None) -> str | None:
    u = urlsplit(url or "")
    route = urlsplit(u.fragment.lstrip("!")) if u.fragment.startswith(("/", "!/")) else u
    for key, value in parse_qsl(route.query) + (parse_qsl(u.query) if route is not u else []):
        if key.lower() in ID_KEYS and re.fullmatch(r"[\w-]{2,100}", value):
            return value
    m = re.search(r"/(?:position[s]?|jobs?|job-info|view|detail)/([\w-]{3,100})(?:/detail)?/?$", route.path)
    if m and m[1] not in {"detail", "list", "search", "apply"}:
        return m[1]
    if u.hostname == "jobs.smartrecruiters.com":
        num = re.search(r"/(\d{10,})(?:-|$)", u.path)
        return num[1] if num else None
    return None


def listing_url(url: str) -> str:
    """Drop only known tracking parameters on identified, supported vacancies."""
    parts = urlsplit(url)
    if parts.hostname not in PORTAL_COMPANY or not vacancy_id(url):
        return url
    keep = [part for part in parts.query.split("&")
            if not part.lower().startswith(("utm_", "gclid=", "fbclid="))]
    return parts._replace(query="&".join(keep)).geturl()


def official_identity(url: str | None, company: str | None):
    host = urlsplit(url or "").hostname
    key = vacancy_id(url)
    if company and PORTAL_COMPANY.get(host) == company and key:
        return host, company, key
    return None


def stable_url(url):
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (None, 443):
        return None
    if re.search(r"(?i)/(?:login|oauth|token|session|sso)(?:/|$)", u.path):
        return None
    query = urlencode([(k, v) for k, v in parse_qsl(u.query) if k.lower() in SAFE_QUERY])
    fragment = ""
    if u.fragment.startswith(("/", "!/")):
        path, _, params = u.fragment.partition("?")
        if re.fullmatch(r"!?/[\w/-]+", path):
            safe = urlencode([(k, v) for k, v in parse_qsl(params) if k.lower() in SAFE_QUERY])
            fragment = path + ("?" + safe if safe else "")
    return urlunsplit(("https", u.hostname, u.path, query, fragment))


def fresh(value, minutes=1440):
    try:
        return timedelta(0) <= datetime.now(timezone.utc) - datetime.fromisoformat(value) < timedelta(minutes=minutes)
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Check:
    status: str
    reason: str
    detail: str | None = None
    apply: str | None = None
    clicked: bool = False


def gate(text, url):
    if CLOSED.search(text):
        return "closed", "官网显示已停止招聘"
    if re.search(r"(?m)^\s*(?:已投递|已申请|您已投递该职位|already applied)\s*$", text, re.I):
        return "manual", "页面显示已投递，请核对个人进度"
    if CAUTION.search(text):
        return "manual", "需要人工确认或安全验证"
    if GATE.search(text) or re.search(r"/(?:login|signin|sign-in)(?:[/?#]|$)", url, re.I):
        return "login_required", "需登录后继续，尚未确认表单"
    return None


def same_title(title, text):
    def norm(s):
        return re.sub(r"[\W_]+", "", s.casefold())
    return len(norm(title)) >= 3 and norm(title) in norm(text)


async def form_visible(page, *, scroll=False):
    # Require more than a newsletter field or a hidden template.
    for frame in page.frames:
        if urlsplit(frame.url).hostname != urlsplit(page.url).hostname:
            continue
        if await frame.evaluate(r"""scroll => {
            const form = Array.from(document.querySelectorAll('form, [id*=application], [class*=resume-form]'))
              .find(f => f.offsetWidth && /简历|履历|resume|cv\b|cover letter/i.test(f.innerText)
                && /邮箱|姓名|email|first name/i.test(f.innerText)
                && Array.from(f.querySelectorAll('input:not([type=hidden]):not([type=submit]),textarea'))
                  .filter(el => !el.disabled && el.getClientRects().length && getComputedStyle(el).visibility === 'visible').length >= 2);
            if (form && scroll) {
                const field = form.querySelector('input:not([type=hidden]):not([disabled])');
                (field || form).scrollIntoView({block: 'center', behavior: 'instant'});
            }
            return Boolean(form);
        }""", scroll):
            return True
    return False


async def inspect_page(page, job):
    source = stable_url(job.source_url)
    host = urlsplit(source).hostname if source else None
    key = job.external_job_id or vacancy_id(source)
    if not source or not key or vacancy_id(source) != key:
        return Check("manual", "缺少可核对的职位编号或安全详情链接")
    response = await page.goto(source, wait_until="domcontentloaded", timeout=22000)
    for _ in range(12):
        await page.wait_for_timeout(900)
        text = await page.locator("body").inner_text(timeout=5000)
        status = gate(text, page.url)
        if status or (same_title(job.title, text[:800]) and len(text) > 140):
            break
    if status:
        return Check(*status)
    if response and response.status >= 400:
        return Check("broken" if response.status in (404, 410) else "unavailable", f"详情页 HTTP {response.status}")
    detail = stable_url(page.url)
    if not detail or urlsplit(detail).hostname != host or vacancy_id(detail) != key:
        return Check("broken", "跳转后未保留同一职位编号")
    deadline = re.search(r"(?:投递|申请|招聘)?截止(?:日期|时间)?[：:\s]*(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})", text)
    if deadline:
        cutoff = datetime(*map(int, deadline.groups())).date()
        if cutoff < datetime.now(timezone(timedelta(hours=8))).date():
            return Check("closed", "官网标明的申请截止日期已过", detail)
    if not same_title(job.title, text[:800]):
        return Check("broken" if len(text) > 100 else "unavailable", "无法核对职位标题或页面未加载完成")
    if host in PORTAL_COMPANY:
        if job.company_name_raw and PORTAL_COMPANY[host] != job.company_name_raw:
            return Check("broken", "招聘站点与企业不符")
    elif not job.company_name_raw or not same_title(job.company_name_raw, (await page.title()) + text[:600]):
        return Check("manual", "请人工核对招聘主体")
    await page.wait_for_timeout(1200)
    status = gate(await page.locator("body").inner_text(timeout=5000), page.url)
    if status:
        return Check(*status, detail)
    if stable_url(page.url) != detail:
        return Check("broken", "页面加载后跳转到了其他地址")
    if await page.get_by_text(re.compile(r"^(?:已投递|已申请|already applied)$", re.I)).locator("visible=true").count():
        return Check("manual", "页面显示已投递，请核对个人进度", detail)
    if await form_visible(page):
        return Check("verified", "岗位详情内可见同一职位的申请表", detail, detail)
    action = page.get_by_text(APPLY, exact=True).locator("visible=true").first
    if not await action.count():
        return Check("manual", "未找到可安全打开的申请入口", detail)
    if await action.evaluate("""el => !!el.closest('form, [disabled], [aria-disabled=true], [type=submit]')"""):
        return Check("manual", "按钮被禁用或可能直接提交", detail)
    if host not in PORTAL_COMPANY:
        return Check("manual", "未知按钮行为，请在官网核对", detail)
    # No session, no resume. Only allow read-only network requests after navigation.
    await page.context.route("**/*", lambda route: route.abort() if route.request.method not in
                             {"GET", "HEAD", "OPTIONS"} else route.fallback())
    await action.click(timeout=4000)
    for _ in range(8):
        await page.wait_for_timeout(800)
        dest = page.context.pages[-1]
        body = await dest.locator("body").inner_text(timeout=5000)
        status = gate(body, dest.url)
        if status or await form_visible(dest):
            break
    if status:
        return Check(*status, detail, clicked=True)
    dest_key = vacancy_id(dest.url)
    same_job = dest_key == key or (not dest_key and same_title(job.title, body[:800]))
    if urlsplit(dest.url).hostname == host and same_job and await form_visible(dest):
        direct = stable_url(dest.url)
        if not direct or vacancy_id(direct) != key or direct != dest.url:
            direct = detail
        return Check("verified", "打开原岗位后点击投递，已核对申请表", detail, direct, True)
    return Check("manual", "点击后未能确认同一职位的申请表", detail, clicked=True)


async def probe(browser, job, screenshot=None):
    host = urlsplit(job.source_url or "").hostname
    from app.search_agent.career_site_catalog import VERIFIED_CAREER_SITES
    trusted = set(PORTAL_COMPANY) | CONTROL_HOSTS | {urlsplit(v[0]).hostname for v in VERIFIED_CAREER_SITES.values()}
    if host not in trusted:
        return Check("manual", "未接入该招聘站点，请人工核实")
    context = await browser.new_context(locale="zh-CN", service_workers="block", accept_downloads=False)
    async def protect(route):
        u = urlsplit(route.request.url)
        if u.scheme != "https" or (route.request.is_navigation_request() and u.hostname != host):
            return await route.abort()
        if re.search(r"/(?:submit|upload|deliver|sendcode)(?:[/?]|$)", u.path, re.I):
            return await route.abort()
        await route.continue_()
    try:
        await context.route("**/*", protect)
        page = await context.new_page()
        result = await inspect_page(page, job)
        if screenshot:
            current = context.pages[-1]
            try:
                if result.status == "verified":
                    await form_visible(current, scroll=True)
                    await current.wait_for_timeout(300)
                await current.screenshot(path=str(screenshot), timeout=7000)
            except BrowserError:
                pass  # Diagnostics must not turn an accessible application into a failure.
        return result
    finally:
        await context.close()


async def verify(job, screenshot=None):
    from app.connectors.industry_portal import browser_options
    if not job.source_url:
        return Check("manual", "缺少来源链接")
    try:
        async with async_playwright() as w:
            browser = await w.chromium.launch(**browser_options())
            try:
                result = await probe(browser, job, screenshot)
                if result.status == "verified":
                    repeat = await probe(browser, job)
                    if repeat.status != "verified" or repeat.detail != result.detail or repeat.apply != result.apply:
                        return Check("unavailable", "新会话未能复现申请表", result.detail)
                return result
            finally:
                await browser.close()
    except (BrowserError, ValueError, OSError, asyncio.TimeoutError):
        return Check("unavailable", "加载失败或跳转受限，请稍后重试")
