globalThis.LocalJobAdapters.liepin = new globalThis.LocalJobAdapterBase(
  "liepin",
  [/\/job\/([^/?#]+)\.shtml/i, /\/job\/([A-Za-z0-9_-]+)/i],
  ['a[href*="/job/"]', '[class*="job-card"] a', '[class*="jobCard"] a'],
  ['input[placeholder*="职位"]', 'input[placeholder*="关键词"]', 'input[type="search"]']
);
