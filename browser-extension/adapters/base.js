globalThis.LocalJobAdapters = globalThis.LocalJobAdapters || {};

globalThis.LocalJobAdapterBase = class LocalJobAdapterBase {
  constructor(platform, detailPatterns, listSelectors, searchSelectors) {
    this.platform = platform;
    this.detailPatterns = detailPatterns;
    this.listSelectors = listSelectors;
    this.searchSelectors = searchSelectors;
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

  collectJobLinks() {
    const candidates = new Set();
    for (const selector of this.listSelectors) {
      for (const anchor of document.querySelectorAll(selector)) {
        const raw = anchor.href || anchor.closest("a")?.href;
        if (!raw) continue;
        try {
          const url = new URL(raw, location.href);
          if (url.hostname === location.hostname && this.isDetailUrl(url.href)) {
            url.hash = "";
            candidates.add(url.href);
          }
        } catch (_) {
          // Ignore malformed links from third-party widgets.
        }
      }
    }
    if (!candidates.size) {
      for (const anchor of document.querySelectorAll("a[href]")) {
        if (this.isDetailUrl(anchor.href)) candidates.add(anchor.href.split("#")[0]);
      }
    }
    return [...candidates];
  }

  captureDetail() {
    const root = document.querySelector("main, [class*='job-detail'], [class*='jobDetail'], article") || document.body;
    const text = (root?.innerText || document.body?.innerText || "").trim();
    const heading = document.querySelector("h1, [class*='job-name'], [class*='jobName']")?.textContent?.trim();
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
      source_url: location.href.split("#")[0],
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
      message: "已填写岗位关键词。请检查城市、薪资、经验等平台条件，手动开始搜索后点击恢复。"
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
