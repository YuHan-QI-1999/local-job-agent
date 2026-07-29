const PLATFORM_HOME = {
  boss: "https://www.zhipin.com/",
  liepin: "https://www.liepin.com/",
  zhaopin: "https://www.zhaopin.com/",
  nowcoder: "https://www.nowcoder.com/"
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

async function captureCurrent(tab, task) {
  const state = await send(tab.id, { type: "DETECT_STATE", platform: task.platform });
  if (state?.blocking) return pause(task, state.blocking.reason, state.blocking.message);
  if (!state?.is_detail) return pause(task, "open_detail", "请打开一个详情页后恢复任务。");
  const result = await send(tab.id, { type: "CAPTURE_DETAIL", platform: task.platform });
  if (!result?.ok || !result.capture?.text) return pause(task, "layout_changed", "未能读取岗位详情，请检查页面结构。", result || {});
  let screenshot = null;
  try { screenshot = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" }); } catch (_) {}
  await api(`/browser/tasks/${task.id}/captures`, {
    method: "POST", body: JSON.stringify({ ...result.capture, screenshot_data_url: screenshot })
  });
  return { ok: true };
}

async function runListTask(tab, task) {
  const seen = new Set();
  let page = 1;
  while (page <= task.max_pages && seen.size < task.max_jobs) {
    const listUrl = (await chrome.tabs.get(tab.id)).url;
    const state = await send(tab.id, { type: "DETECT_STATE", platform: task.platform });
    if (state?.blocking) return pause(task, state.blocking.reason, state.blocking.message);
    const list = await send(tab.id, { type: "COLLECT_LINKS", platform: task.platform });
    const links = (list?.links || []).filter((url) => !seen.has(url));
    await heartbeat(task, page, seen.size + links.length);
    if (!links.length) {
      return pause(task, "layout_changed", "没有识别到岗位链接；请确认当前是搜索结果页。", { url: listUrl });
    }
    for (const url of links) {
      if (seen.size >= task.max_jobs) break;
      seen.add(url);
      await navigate(tab.id, url);
      const captured = await captureCurrent(tab, task);
      if (!captured.ok) return captured;
      await navigate(tab.id, listUrl);
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
    if (page >= task.max_pages || seen.size >= task.max_jobs) break;
    const beforeUrl = (await chrome.tabs.get(tab.id)).url;
    const moved = await send(tab.id, { type: "NEXT_PAGE", platform: task.platform });
    if (!moved?.moved) break;
    await new Promise((resolve) => setTimeout(resolve, 2000));
    const afterUrl = (await chrome.tabs.get(tab.id)).url;
    if (afterUrl !== beforeUrl) await new Promise((resolve) => setTimeout(resolve, 800));
    page += 1;
  }
  return { ok: true, captured: seen.size, pages: page };
}

async function runTask(task) {
  let tab = await activeTab();
  if (!tab?.id) throw new Error("没有活动浏览器标签页");
  const requestedUrl = task.query?.source_url;
  if (task.mode === "search_url" && requestedUrl && tab.url !== requestedUrl) {
    await navigate(tab.id, requestedUrl);
  } else if (task.mode === "condition_form" && !String(tab.url || "").includes(PLATFORM_HOME[task.platform].split("//")[1].split("/")[0])) {
    await navigate(tab.id, PLATFORM_HOME[task.platform]);
  }
  tab = await chrome.tabs.get(tab.id);
  const state = await send(tab.id, { type: "DETECT_STATE", platform: task.platform });
  if (state?.blocking) return pause(task, state.blocking.reason, state.blocking.message);

  if (task.mode === "condition_form" && !state?.links && !state?.is_detail) {
    const prepared = await send(tab.id, { type: "PREPARE_SEARCH", platform: task.platform, query: task.query });
    return pause(task, prepared.reason || "confirm_search_conditions", prepared.message || "请确认平台搜索条件后恢复。", prepared);
  }
  if (task.mode === "current_page" && state?.is_detail) {
    const result = await captureCurrent(tab, task);
    if (result.ok) await api(`/browser/tasks/${task.id}/complete`, { method: "POST", body: JSON.stringify({ status: "completed", message: "当前资料已保存。" }) });
    return result;
  }
  const result = await runListTask(tab, task);
  if (result.ok) {
    await api(`/browser/tasks/${task.id}/complete`, {
      method: "POST", body: JSON.stringify({ status: "completed", message: `完成 ${result.pages} 页采集。` })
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
