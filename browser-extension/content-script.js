function currentAdapter(expectedPlatform) {
  const platform = expectedPlatform || (
    location.hostname.endsWith("zhipin.com") ? "boss" :
    location.hostname.endsWith("liepin.com") ? "liepin" :
    location.hostname.endsWith("zhaopin.com") ? "zhaopin" :
    location.hostname.endsWith("nowcoder.com") ? "nowcoder" : null
  );
  return platform ? globalThis.LocalJobAdapters[platform] : null;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const adapter = currentAdapter(message.platform);
  if (!adapter) {
    sendResponse({ ok: false, reason: "unsupported_page", message: "当前页面不是受支持的招聘平台。" });
    return;
  }
  Promise.resolve().then(async () => {
    const blocking = adapter.detectBlockingState();
    if (blocking && message.type !== "DETECT_STATE") return { ok: false, blocking };
    switch (message.type) {
      case "DETECT_STATE":
        return { ok: true, blocking, is_detail: adapter.isDetailUrl(), links: adapter.collectJobLinks().length };
      case "COLLECT_LINKS":
        return { ok: true, links: adapter.collectJobLinks() };
      case "COLLECT_CANDIDATES":
        return { ok: true, candidates: adapter.collectJobCandidates() };
      case "CAPTURE_DETAIL":
        return { ok: true, capture: adapter.captureDetail() };
      case "PREPARE_SEARCH":
        return adapter.prepareSearch(message.query || {});
      case "SCRAPE_FILTERS":
        return { ok: true, filters: adapter.scrapeFilterOptions() };
      case "NEXT_PAGE":
        return { ok: true, ...(await adapter.nextPage()) };
      default:
        return { ok: false, reason: "unknown_command" };
    }
  }).then(sendResponse).catch((error) => sendResponse({ ok: false, reason: "content_error", message: String(error) }));
  return true;
});
