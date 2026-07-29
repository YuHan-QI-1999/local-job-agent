globalThis.LocalJobAdapters.boss = new globalThis.LocalJobAdapterBase(
  "boss",
  [/\/job_detail\/([A-Za-z0-9_-]+)/i],
  ['a[href*="/job_detail/"]', '.job-card-wrapper a', '[class*="job-card"] a'],
  ['input[name="query"]', 'input[placeholder*="搜索职位"]', 'input[placeholder*="职位"]']
);
