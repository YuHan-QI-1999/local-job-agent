globalThis.LocalJobAdapters.boss = new globalThis.LocalJobAdapterBase(
  "boss",
  [/\/job_detail\/([A-Za-z0-9_-]+)/i],
  ['a[href*="/job_detail/"]', '.job-card-wrapper a', '[class*="job-card"] a'],
  ['input[name="query"]', 'input[placeholder*="搜索职位"]', 'input[placeholder*="职位"]'],
  {
    city: ["城市", "工作城市"],
    experience: ["工作经验", "经验要求"],
    education: ["学历要求", "学历"],
    candidate_type: ["求职类型", "招聘类型"],
    job_type: ["职位类型", "工作性质"],
    company_size: ["公司规模"]
  }
);

// Run in the BOSS page context to inspect the platform's current visible
// filter labels. The values are discovered from the page instead of keeping
// brittle numeric query codes in the extension.
globalThis.scrapeBossFilterOptions = () => globalThis.LocalJobAdapters.boss.scrapeFilterOptions();
