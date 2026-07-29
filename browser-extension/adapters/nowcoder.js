class NowcoderInterviewAdapter extends globalThis.LocalJobAdapterBase {
  constructor() {
    super(
      "nowcoder",
      [/\/discuss\/(\d+)/i, /\/feed\/main\/detail\/([A-Za-z0-9_-]+)/i],
      ['a[href*="/discuss/"]', 'a[href*="/feed/main/detail/"]'],
      ['input[placeholder*="搜索"]', 'input[type="search"]', 'input[class*="search"]']
    );
  }

  detectBlockingState() {
    const base = super.detectBlockingState();
    if (base) return base;
    const body = document.body?.innerText || "";
    if (/内容已删除|帖子不存在|无权限查看/.test(body)) {
      return { reason: "content_unavailable", message: "这条面经已删除或当前账号无权查看，任务已暂停。" };
    }
    return null;
  }

  collectJobLinks() {
    const links = super.collectJobLinks();
    return links.filter((url) => /nowcoder\.com\/(?:discuss\/|feed\/main\/detail\/)/i.test(url));
  }

  captureDetail() {
    const root =
      document.querySelector("article, [class*='nc-post-content'], [class*='detail-content'], [class*='feed-content'], [class*='discuss-main']") ||
      document.querySelector("main") || document.body;
    const clone = root.cloneNode(true);
    clone.querySelectorAll("script, iframe, object, embed, form, button, input, textarea").forEach((element) => element.remove());
    const title = document.querySelector("h1, [class*='post-title'], [class*='tw-font-bold']")?.textContent?.trim();
    const author = document.querySelector('a[href*="/users/"]')?.textContent?.trim() || "";
    const text = (root.innerText || "").trim();
    const time = text.match(/\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?/)?.[0] || "";
    const safeTitle = (title || document.title || "牛客面经").replace(/[&<>\"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[character]));
    return {
      source_url: location.href.split("#")[0],
      title: title || document.title || "牛客面经",
      text,
      html: `<!doctype html><html><head><meta charset="utf-8"><title>${safeTitle}</title></head><body>${clone.outerHTML}</body></html>`,
      platform_job_id: this.extractJobId(location.href),
      metadata: { page_title: document.title, author, published_at: time, captured_by: "local-job-agent-extension", artifact_kind: "interview_experience" }
    };
  }

  prepareSearch(query) {
    const result = super.prepareSearch({ keyword: query.keyword || "" });
    if (!result.ok) return result;
    return {
      ...result,
      message: "已填写面经搜索词。请执行搜索，回到本地应用点击“我已处理，恢复任务”，再在扩展中继续。"
    };
  }
}

globalThis.LocalJobAdapters.nowcoder = new NowcoderInterviewAdapter();
