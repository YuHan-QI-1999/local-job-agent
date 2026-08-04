const serverUrl = document.getElementById("serverUrl");
const browserToken = document.getElementById("browserToken");
const status = document.getElementById("status");

chrome.storage.local.get(["serverUrl", "browserToken"]).then((stored) => {
  if (stored.serverUrl) serverUrl.value = stored.serverUrl;
  if (stored.browserToken) browserToken.value = stored.browserToken;
});

function show(value) {
  status.textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

document.getElementById("save").addEventListener("click", async () => {
  await chrome.storage.local.set({ serverUrl: serverUrl.value.trim(), browserToken: browserToken.value.trim() });
  show("正在验证……");
  chrome.runtime.sendMessage({ type: "VERIFY" }, (result) => {
    show(result?.ok ? "连接成功。以后执行任务无需重复填写口令。" : result);
  });
});

document.getElementById("run").addEventListener("click", () => {
  show("正在执行，请保持目标平台标签页可见……");
  chrome.runtime.sendMessage({ type: "RUN_NEXT" }, show);
});
