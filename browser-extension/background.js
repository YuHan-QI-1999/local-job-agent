const PLATFORM_HOME = {
  boss: "https://www.zhipin.com/web/geek/jobs",
  liepin: "https://www.liepin.com/",
  zhaopin: "https://www.zhaopin.com/",
  nowcoder: "https://www.nowcoder.com/"
};

const PLATFORM_SEARCH_PATH = {
  boss: "/web/geek/job",
  liepin: "/zhaopin",
  zhaopin: "/sou"
};

async function config() {
  const stored = await chrome.storage.local.get(["serverUrl", "browserToken"]);
  return {
    serverUrl: (stored.serverUrl || "http://127.0.0.1:8000/api").replace(/\/$/, ""),
    browserToken: stored.browserToken || ""
  };
}

async function api(path, options = {}) {
  const cfg = await config();
  const response = await fetch(`${cfg.serverUrl}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-Browser-Token": cfg.browserToken,
      ...(options.headers || {})
    }
  });
  if (!response.ok) throw new Error(`${response.status}: ${await response.text()}`);
  return response.status === 204 ? null : response.json();
}

function activeTab() {
  return chrome.tabs.query({ active: true, currentWindow: true }).then((tabs) => tabs[0]);
}

function waitForTab(tabId, timeoutMs = 30000) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      chrome.tabs.onUpdated.removeListener(listener);
      reject(new Error("页面加载超时"));
    }, timeoutMs);
    const listener = (updatedId, info) => {
      if (updatedId === tabId && info.status === "complete") {
        clearTimeout(timer);
        chrome.tabs.onUpdated.removeListener(listener);
        setTimeout(resolve, 800);
      }
    };
    chrome.tabs.onUpdated.addListener(listener);
  });
}

async function navigate(tabId, url) {
  const waiting = waitForTab(tabId);
  await chrome.tabs.update(tabId, { url, active: true });
  await waiting;
}

async function send(tabId, message) {
  try {
    return await chrome.tabs.sendMessage(tabId, message);
  } catch (_) {
    await chrome.scripting.executeScript({ target: { tabId }, files: [
      "adapters/base.js", `adapters/${message.platform}.js`, "content-script.js"
    ] });
    return chrome.tabs.sendMessage(tabId, message);
  }
}

async function pause(task, reason, message, metadata = {}) {
  await api(`/browser/tasks/${task.id}/pause`, {
    method: "POST", body: JSON.stringify({ reason, message, metadata })
  });
  return { ok: false, waiting_user: true, reason, message };
}

async function heartbeat(task, pageNumber, discoveredCount) {
  return api(`/browser/tasks/${task.id}/heartbeat`, {
    method: "POST", body: JSON.stringify({ page_number: pageNumber, discovered_count: discoveredCount })
  });
}

async function captureCurrent(tab, task, allowScreenshot = true) {
  const state = await send(tab.id, { type: "DETECT_STATE", platform: task.platform });
  if (state?.blocking) return pause(task, state.blocking.reason, state.blocking.message);
  if (!state?.is_detail) return pause(task, "open_detail", "请打开一个详情页后恢复任务。");
  const result = await send(tab.id, { type: "CAPTURE_DETAIL", platform: task.platform });
  if (!result?.ok || !result.capture?.text) return pause(task, "layout_changed", "未能读取岗位详情，请检查页面结构。", result || {});
  const quality = captureQuality(result.capture, task);
  if (!quality.accepted) return { ok: true, skipped: true, reason: quality.reason };
  let screenshot = null;
  if (allowScreenshot) {
    try { screenshot = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" }); } catch (_) {}
  }
  await api(`/browser/tasks/${task.id}/captures`, {
    method: "POST", body: JSON.stringify({ ...result.capture, screenshot_data_url: screenshot })
  });
  return { ok: true };
}

function normalized(value) {
  return String(value || "").toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g, "");
}

function captureQuality(capture, task) {
  const title = normalized(capture.title);
  const haystack = normalized(`${capture.title} ${capture.text}`);
  const generic = ["下载app", "不错过boss", "boss每一条消息", "职位详情", "请登录", "首页"];
  if (!title || generic.some((item) => title.includes(item)) || String(capture.text || "").trim().length < 80) {
    return { accepted: false, reason: "页面不是有效岗位详情" };
  }
  const excluded = (task.query?.exclude_keywords || []).map(normalized).filter(Boolean);
  if (excluded.some((item) => haystack.includes(item))) return { accepted: false, reason: "命中排除关键词" };
  const roles = [...(task.query?.roles || []), ...(task.query?.role_aliases || [])].map(normalized).filter(Boolean);
  if (roles.length && !roles.some((item) => haystack.includes(item))) {
    const exploreKeywords = task.query?.search_mode === "explore" ? (task.query?.keywords || []).map(normalized).filter(Boolean) : [];
    if (!exploreKeywords.some((item) => haystack.includes(item))) return { accepted: false, reason: "未命中核心岗位方向" };
  }
  return { accepted: true };
}

function candidateScore(candidate, task) {
  const title = normalized(candidate.title);
  const text = normalized(`${candidate.title || ""} ${candidate.snippet || ""}`);
  const roles = [...(task.query?.roles || []), ...(task.query?.role_aliases || [])]
    .map(normalized).filter(Boolean);
  const preferred = (task.query?.keywords || []).map(normalized).filter(Boolean);
  const excluded = (task.query?.exclude_keywords || []).map(normalized).filter(Boolean);
  if (excluded.some((item) => text.includes(item))) return -1000;
  let score = 0;
  for (const role of roles) {
    if (title.includes(role)) score += 100;
    else if (text.includes(role)) score += 35;
  }
  for (const keyword of preferred) if (text.includes(keyword)) score += 8;
  const candidateTypes = task.query?.candidate_types || [];
  if (candidateTypes.some((item) => text.includes(normalized(item)))) score += 15;
  if ((task.query?.cities || []).some((item) => text.includes(normalized(item)))) score += 6;
  return score;
}

function randomDelay(minimum, maximum) {
  return new Promise((resolve) => setTimeout(resolve, minimum + Math.floor(Math.random() * (maximum - minimum + 1))));
}

async function captureInBackground(url, task) {
  const detailTab = await chrome.tabs.create({ url, active: false });
  try {
    if (detailTab.status !== "complete") await waitForTab(detailTab.id);
    const current = await chrome.tabs.get(detailTab.id);
    return await captureCurrent(current, task, false);
  } finally {
    try { await chrome.tabs.remove(detailTab.id); } catch (_) {}
  }
}

async function runListTask(tab, task) {
  const seen = new Set();
  let capturedCount = 0;
  let skippedCount = 0;
  let page = 1;
  while (page <= task.max_pages && seen.size < task.max_jobs) {
    const listUrl = (await chrome.tabs.get(tab.id)).url;
    const state = await send(tab.id, { type: "DETECT_STATE", platform: task.platform });
    if (state?.blocking) return pause(task, state.blocking.reason, state.blocking.message);
    const list = await send(tab.id, { type: "COLLECT_CANDIDATES", platform: task.platform });
    const candidates = (list?.candidates || [])
      .filter((item) => item?.url && !seen.has(item.url))
      .sort((left, right) => task.platform === "company_official"
        ? candidateScore(right, task) - candidateScore(left, task) : 0);
    const links = candidates.map((item) => item.url);
    await heartbeat(task, page, seen.size + links.length);
    if (!links.length) {
      return pause(task, "layout_changed", "没有识别到岗位链接；请确认当前是搜索结果页。", { url: listUrl });
    }
    for (const url of links) {
      if (seen.size >= task.max_jobs) break;
      seen.add(url);
      const captured = await captureInBackground(url, task);
      if (!captured.ok) return captured;
      if (captured.skipped) skippedCount += 1; else capturedCount += 1;
      await randomDelay(2200, 4800);
    }
    if (page >= task.max_pages || seen.size >= task.max_jobs) break;
    const beforeUrl = (await chrome.tabs.get(tab.id)).url;
    const moved = await send(tab.id, { type: "NEXT_PAGE", platform: task.platform });
    if (!moved?.moved) break;
    await randomDelay(3500, 6500);
    const afterUrl = (await chrome.tabs.get(tab.id)).url;
    if (afterUrl !== beforeUrl) await new Promise((resolve) => setTimeout(resolve, 800));
    page += 1;
  }
  return { ok: true, captured: capturedCount, skipped: skippedCount, pages: page };
}

async function runCompanyOfficialTask(tab, task) {
  const terms = [...new Set([...(task.query?.roles || []), ...(task.query?.role_aliases || [])]
    .map((item) => String(item || "").trim()).filter(Boolean))];
  if (!terms.length) terms.push("");
  const candidates = new Map();
  let searches = 0;
  for (const term of terms) {
    if (searches > 0 && task.query?.source_url) {
      await navigate(tab.id, task.query.source_url);
      tab = await chrome.tabs.get(tab.id);
    }
    const prepared = await send(tab.id, {
      type: "PREPARE_SEARCH", platform: task.platform,
      query: { ...task.query, roles: term ? [term] : [], role_aliases: [] }
    });
    if (prepared?.blocking) return pause(task, prepared.blocking.reason, prepared.blocking.message);
    if (prepared?.ok && prepared.auto_submitted) await randomDelay(1800, 3000);
    const list = await send(tab.id, { type: "COLLECT_CANDIDATES", platform: task.platform });
    for (const item of list?.candidates || []) {
      if (item?.url && !candidates.has(item.url)) candidates.set(item.url, item);
    }
    searches += 1;
    await heartbeat(task, searches, candidates.size);
    // Without a search box this is a plain visible list; repeating the same
    // page for every alias would add no coverage.
    if (!prepared?.ok) break;
  }
  const ranked = [...candidates.values()]
    .sort((left, right) => candidateScore(right, task) - candidateScore(left, task))
    .slice(0, task.max_jobs);
  if (!ranked.length) {
    return pause(task, "layout_changed", "官网已打开，但没有识别到职位列表。请确认招聘类型或当前页面。", { url: tab.url });
  }
  let capturedCount = 0;
  let skippedCount = 0;
  for (const item of ranked) {
    const captured = await captureInBackground(item.url, task);
    if (!captured.ok) return captured;
    if (captured.skipped) skippedCount += 1; else capturedCount += 1;
    await randomDelay(1800, 3600);
  }
  return { ok: true, captured: capturedCount, skipped: skippedCount, pages: searches };
}

async function runTask(task) {
  let tab = await activeTab();
  if (!tab?.id) throw new Error("没有活动浏览器标签页");
  const requestedUrl = task.query?.source_url;
  if (task.mode === "search_url" && requestedUrl && tab.url !== requestedUrl) {
    await navigate(tab.id, requestedUrl);
  } else if (task.mode === "condition_form" && (!String(tab.url || "").includes(PLATFORM_HOME[task.platform].split("//")[1].split("/")[0]) || (PLATFORM_SEARCH_PATH[task.platform] && !String(tab.url || "").includes(PLATFORM_SEARCH_PATH[task.platform])))) {
    await navigate(tab.id, PLATFORM_HOME[task.platform]);
  }
  tab = await chrome.tabs.get(tab.id);
  const state = await send(tab.id, { type: "DETECT_STATE", platform: task.platform });
  if (state?.blocking) return pause(task, state.blocking.reason, state.blocking.message);

  const searchAlreadyConfirmed = (task.events || []).some((event) => event.event_type === "waiting_user" && event.message?.includes("搜索"));
  if (task.mode === "condition_form" && !searchAlreadyConfirmed) {
    const prepared = await send(tab.id, { type: "PREPARE_SEARCH", platform: task.platform, query: task.query });
    return pause(task, prepared.reason || "confirm_search_conditions", prepared.message || "请确认平台搜索条件后恢复。", prepared);
  }
  if (task.mode === "current_page" && state?.is_detail) {
    const result = await captureCurrent(tab, task);
    if (result.ok) await api(`/browser/tasks/${task.id}/complete`, { method: "POST", body: JSON.stringify({ status: "completed", message: "当前资料已保存。" }) });
    return result;
  }
  const result = task.platform === "company_official"
    ? await runCompanyOfficialTask(tab, task)
    : await runListTask(tab, task);
  if (result.ok) {
    await api(`/browser/tasks/${task.id}/complete`, {
      method: "POST", body: JSON.stringify({ status: "completed", message: `完成 ${result.pages} 页采集，保存 ${result.captured} 个相关岗位，过滤 ${result.skipped} 个无关或无效页面。` })
    });
  }
  return result;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.type === "VERIFY") {
    api("/browser/verify", { method: "POST", body: "{}" }).then(sendResponse).catch((error) => sendResponse({ ok: false, error: String(error) }));
    return true;
  }
  if (message.type === "RUN_NEXT") {
    api("/browser/tasks/next").then(async (task) => {
      if (!task) return { ok: true, empty: true, message: "没有待执行的浏览器任务。" };
      return runTask(task);
    }).then(sendResponse).catch((error) => sendResponse({ ok: false, error: String(error) }));
    return true;
  }
});
