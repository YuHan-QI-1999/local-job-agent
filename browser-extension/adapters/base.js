globalThis.LocalJobAdapters = globalThis.LocalJobAdapters || {};

globalThis.LocalJobAdapterBase = class LocalJobAdapterBase {
  constructor(platform, detailPatterns, listSelectors, searchSelectors, filterGroups = {}) {
    this.platform = platform;
    this.detailPatterns = detailPatterns;
    this.listSelectors = listSelectors;
    this.searchSelectors = searchSelectors;
    this.filterGroups = filterGroups;
  }

  isDetailUrl(url = location.href) {
    return this.detailPatterns.some((pattern) => pattern.test(url));
  }

  detectBlockingState() {
    const body = document.body?.innerText || "";
    if (/验证码|安全验证|拖动.*滑块|完成验证|captcha/i.test(body) || document.querySelector('iframe[src*="captcha"], [class*="captcha"], [id*="captcha"]')) {
      return { reason: "captcha_required", message: "页面要求验证码或安全验证，请手动处理后恢复任务。" };
    }
    if (/请登录|登录后查看|扫码登录|手机号登录/.test(body) && !this.collectJobLinks().length) {
      return { reason: "login_required", message: "招聘平台需要登录，请登录后恢复任务。" };
    }
    if (/访问异常|操作频繁|存在风险|账号异常|稍后再试|异常请求/.test(body)) {
      return { reason: "risk_control", message: "平台触发风险控制，任务已停止自动操作。" };
    }
    return null;
  }

  acceptsHost(host) {
    return host === location.hostname;
  }

  sourceUrl(raw) {
    const url = new URL(raw, location.href);
    if (!/^#!?\//.test(url.hash)) url.hash = "";
    return url.href;
  }

  collectJobLinks() {
    return this.collectJobCandidates().map((item) => item.url);
  }

  collectJobCandidates() {
    const candidates = new Set();
    const details = new Map();
    for (const selector of this.listSelectors) {
      for (const anchor of document.querySelectorAll(selector)) {
        const raw = anchor.href || anchor.closest("a")?.href;
        if (!raw) continue;
        try {
          const url = new URL(raw, location.href);
          if (this.acceptsHost(url.hostname) && this.isDetailUrl(url.href)) {
            url.href = this.sourceUrl(url.href);
            candidates.add(url.href);
            const card = anchor.closest("article,li,[class*='card'],[class*='item'],[class*='position'],[class*='job']") || anchor;
            details.set(url.href, {
              url: url.href,
              title: (anchor.textContent || card.querySelector("h1,h2,h3,h4")?.textContent || "").replace(/\s+/g, " ").trim(),
              snippet: (card.textContent || "").replace(/\s+/g, " ").trim().slice(0, 800)
            });
          }
        } catch (_) {
          // Ignore malformed links from third-party widgets.
        }
      }
    }
    if (!candidates.size) {
      for (const anchor of document.querySelectorAll("a[href]")) {
        if (this.acceptsHost(anchor.hostname) && this.isDetailUrl(anchor.href)) {
          const url = this.sourceUrl(anchor.href);
          candidates.add(url);
          details.set(url, { url, title: (anchor.textContent || "").replace(/\s+/g, " ").trim(), snippet: "" });
        }
      }
    }
    return [...candidates].map((url) => details.get(url) || { url, title: "", snippet: "" });
  }

  captureDetail() {
    const root = document.querySelector(".job-detail-box, .job-detail-container, [class*='job-detail'], [class*='jobDetail'], main, article") || document.body;
    const text = (root?.innerText || document.body?.innerText || "").trim();
    const heading = (root.querySelector("[class*='job-name'], [class*='jobName'], h1") || document.querySelector("[class*='job-name'], [class*='jobName'], h1"))?.textContent?.trim();
    const platformJobId = this.extractJobId(location.href);
    const snapshot = root.cloneNode(true);
    snapshot.querySelectorAll("script, iframe, object, embed, form").forEach((element) => element.remove());
    snapshot.querySelectorAll("input").forEach((element) => {
      element.removeAttribute("value");
      element.setAttribute("data-redacted", "true");
    });
    snapshot.querySelectorAll("textarea").forEach((element) => { element.textContent = "[redacted]"; });
    const safeTitle = (document.title || "Job snapshot").replace(/[&<>\"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[character]));
    return {
      source_url: this.sourceUrl(location.href),
      title: heading || document.title || `${this.platform} job`,
      text,
      html: `<!doctype html><html><head><meta charset="utf-8"><title>${safeTitle}</title></head><body>${snapshot.outerHTML}</body></html>`,
      platform_job_id: platformJobId,
      metadata: { page_title: document.title, captured_by: "local-job-agent-extension" }
    };
  }

  extractJobId(url) {
    for (const pattern of this.detailPatterns) {
      const match = url.match(pattern);
      if (match?.[1]) return match[1];
    }
    return null;
  }

  prepareSearch(query) {
    const filters = this.applyFilters(query);
    const input = this.searchSelectors.map((selector) => document.querySelector(selector)).find(Boolean);
    if (!input) return { ok: false, reason: "layout_changed", message: "没有识别到平台搜索框，请手动设置条件。" };
    const keyword = (query.roles || query.keywords || []).join(" ") || query.keyword || "";
    input.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    if (setter) setter.call(input, keyword); else input.value = keyword;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return {
      ok: true,
      requires_confirmation: true,
      reason: "confirm_search_conditions",
      message: `已填写岗位关键词，并匹配 ${filters.applied.length} 项平台筛选。请检查条件后手动开始搜索，再点击恢复。`,
      filters
    };
  }

  scrapeFilterOptions() {
    const result = {};
    for (const [key, headings] of Object.entries(this.filterGroups)) {
      const heading = Array.from(document.querySelectorAll("div,span,dt,label,strong")).find((element) => {
        const text = (element.textContent || "").replace(/\s+/g, "").replace(/[：:]/g, "");
        return headings.some((value) => text === value.replace(/\s+/g, "").replace(/[：:]/g, ""));
      });
      if (!heading) continue;
      let container = heading.parentElement;
      let options = [];
      for (let depth = 0; container && depth < 5; depth += 1, container = container.parentElement) {
        const candidates = Array.from(container.querySelectorAll("a,button,li,label,[role='option']"))
          .map((element) => ({ element, label: (element.textContent || "").replace(/\s+/g, " ").trim() }))
          .filter((item) => item.label && item.label.length <= 24 && !headings.includes(item.label));
        if (candidates.length >= 2 && candidates.length <= 40) {
          options = candidates;
          break;
        }
      }
      if (options.length) result[key] = { headings, options };
    }
    return result;
  }

  applyFilters(query) {
    const groups = this.scrapeFilterOptions();
    const requested = {
      city: query.cities || [],
      experience: query.experiences?.length ? query.experiences : (query.experience ? [query.experience] : []),
      education: query.education ? [query.education] : [],
      candidate_type: query.candidate_types?.length ? query.candidate_types : (query.candidate_type ? [query.candidate_type] : []),
      job_type: query.job_type ? [query.job_type] : [],
      company_size: query.company_sizes || []
    };
    const applied = [];
    const missing = [];
    for (const [key, values] of Object.entries(requested)) {
      if (!values.length) continue;
      const group = groups[key];
      const limit = ["company_size", "experience", "candidate_type"].includes(key) ? 4 : 1;
      for (const value of values.slice(0, limit)) {
        const option = group?.options.find((item) => item.label === value || item.label.includes(value) || value.includes(item.label));
        if (option) {
          option.element.click();
          applied.push({ key, value, matched: option.label });
        } else {
          missing.push({ key, value, available: group?.options.map((item) => item.label).slice(0, 20) || [] });
        }
      }
    }
    return {
      available: Object.fromEntries(Object.entries(groups).map(([key, group]) => [key, group.options.map((item) => item.label)])),
      applied, missing
    };
  }

  async nextPage() {
    const selectors = [
      'button[aria-label*="下一"]', 'a[aria-label*="下一"]',
      'button[title*="下一"]', 'a[title*="下一"]',
      '[class*="next"]:not([disabled])'
    ];
    const next = selectors.map((selector) => document.querySelector(selector)).find((element) => {
      if (!element) return false;
      const text = element.textContent || element.getAttribute("aria-label") || "";
      return /下一|next/i.test(text) && !element.disabled && element.getAttribute("aria-disabled") !== "true";
    });
    if (next) {
      next.click();
      return { moved: true, method: "next_button" };
    }
    const before = document.documentElement.scrollHeight;
    window.scrollTo({ top: before, behavior: "smooth" });
    await new Promise((resolve) => setTimeout(resolve, 1500));
    return { moved: document.documentElement.scrollHeight > before, method: "scroll" };
  }
};
