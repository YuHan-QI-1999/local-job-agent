class CompanyOfficialAdapter extends globalThis.LocalJobAdapterBase {
  constructor() {
    super(
      "company_official",
      [
        /\/(?:position|positions|job|jobs|post|posts|vacancy|recruit)[\/_-]?(?:detail)?\/([A-Za-z0-9_-]{4,})/i,
        /[?&](?:jobAdId|jobId|job_id|postId|positionId|jobUnionId)=([A-Za-z0-9_-]{4,})/i
      ],
      [
        'a[href*="position"]', 'a[href*="/job"]', 'a[href*="post"]',
        'a[href*="vacancy"]', '[class*="job"] a[href]', '[class*="position"] a[href]'
      ],
      [
        'input[type="search"]', 'input[placeholder*="职位"]', 'input[placeholder*="岗位"]',
        'input[placeholder*="关键词"]', 'input[placeholder*="搜索"]',
        'input[placeholder*="position" i]', 'input[placeholder*="job" i]',
        'input[name*="keyword" i]', 'input[name*="search" i]'
      ],
      {
        city: ["城市", "工作地点", "地点", "Location"],
        experience: ["工作经验", "经验要求", "Experience"],
        education: ["学历要求", "学历", "Education"],
        candidate_type: ["招聘类型", "招聘项目", "校园招聘", "实习生招聘", "Recruitment Type"],
        job_type: ["职位类型", "工作性质", "Employment Type"]
      }
    );
  }

  acceptsHost(host) {
    const tenants = {
      "www.agibot.com.cn": "agirobot.jobs.feishu.cn",
      "www.united-imaging.com": "united-imaging.zhiye.com",
      "www.xiaopeng.com": "xiaopeng.jobs.feishu.cn",
      "www.mindray.com": "mindray.zhiye.com"
    };
    return super.acceptsHost(host) || tenants[location.hostname] === host;
  }

  isDetailUrl(url = location.href) {
    if (super.isDetailUrl(url)) return true;
    try {
      const parsed = new URL(url, location.href);
      return /\/(?:position|job|post|vacancy)\/[^/?#]{4,}(?:\/detail)?\/?$/i.test(parsed.pathname);
    } catch (_) {
      return false;
    }
  }

  collectJobCandidates() {
    const candidates = super.collectJobCandidates();
    const seen = new Set(candidates.map((item) => item.url));
    for (const anchor of document.querySelectorAll('a[href]')) {
      let url;
      try { url = new URL(anchor.href, location.href); } catch (_) { continue; }
      if (!this.acceptsHost(url.hostname) || seen.has(url.href)) continue;
      const card = anchor.closest("article,li,[class*='card'],[class*='item'],[class*='position'],[class*='job']") || anchor;
      const text = (card.textContent || anchor.textContent || "").replace(/\s+/g, " ").trim();
      const pathSignal = /(?:position|job|post|vacancy|recruit|detail)/i.test(`${url.pathname}${url.search}`);
      const titleSignal = /(?:开发|研发|工程师|实习|算法|测试|产品|运营|developer|engineer|intern)/i.test(text);
      if (!pathSignal || !titleSignal) continue;
      url.href = this.sourceUrl(url.href);
      seen.add(url.href);
      candidates.push({
        url: url.href,
        title: (anchor.textContent || card.querySelector("h1,h2,h3,h4")?.textContent || "").replace(/\s+/g, " ").trim(),
        snippet: text.slice(0, 800)
      });
    }
    return candidates;
  }

  async prepareSearch(query) {
    const filters = this.applyFilters(query);
    const input = this.searchSelectors.map((selector) => document.querySelector(selector)).find(Boolean);
    if (!input) {
      return { ok: false, reason: "search_box_not_found", message: "未识别到搜索框，将尝试读取当前岗位列表。", filters };
    }
    const keyword = (query.roles || [])[0] || (query.role_aliases || [])[0] || query.keyword || "";
    input.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    if (setter) setter.call(input, keyword); else input.value = keyword;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }));
    input.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", bubbles: true }));
    const button = Array.from(document.querySelectorAll("button,[role='button'],a")).find((element) =>
      /^(搜索|查询|search)$/i.test((element.textContent || element.getAttribute("aria-label") || "").trim())
    );
    if (button) button.click();
    await new Promise((resolve) => setTimeout(resolve, 1800));
    return { ok: true, auto_submitted: true, keyword, filters };
  }
}

globalThis.LocalJobAdapters.company_official = new CompanyOfficialAdapter();
