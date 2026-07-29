globalThis.LocalJobAdapters.zhaopin = new globalThis.LocalJobAdapterBase(
  "zhaopin",
  [/\/jobdetail\/([A-Za-z0-9_-]+)/i, /\/jobs\/details\/([A-Za-z0-9_-]+)/i],
  ['a[href*="/jobdetail/"]', 'a[href*="/jobs/details/"]', '[class*="joblist"] a'],
  ['input[placeholder*="职位"]', 'input[placeholder*="关键词"]', 'input[type="search"]']
);
