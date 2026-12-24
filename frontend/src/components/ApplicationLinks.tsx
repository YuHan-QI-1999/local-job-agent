import React, { useEffect, useState } from "react";

export type ApplicationLinkData = {
  id: string;
  source_url?: string | null;
  detail_url?: string | null;
  apply_url?: string | null;
  verification_reason?: string | null;
  application_status?: string;
  verified_at?: string | null;
  personal_status?: string | null;
  personal_checked_at?: string | null;
};
export type CheckLink = (jobId: string, report: boolean, deferRefresh?: boolean) => Promise<ApplicationLinkData>;
export type ConfirmLink = (jobId: string, status: string | null) => Promise<void>;

const labels: Record<string, string> = {
  unchecked: "待验证", checking: "验证中", verified: "已见申请表", login_required: "需登录",
  manual: "需人工核对", unavailable: "暂时无法确认", closed: "已下线", broken: "链接有误",
};

export default function ApplicationLinks({ job, onCheck, onConfirm, locked }: { job: ApplicationLinkData; onCheck: CheckLink; onConfirm: ConfirmLink; locked?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());
  const expiry = Date.parse(job.verified_at || "") + 86400000;
  useEffect(() => {
    if (job.application_status !== "verified" || !Number.isFinite(expiry)) return;
    const timer = window.setTimeout(() => setNow(Date.now()), Math.max(0, expiry - Date.now()));
    return () => window.clearTimeout(timer);
  }, [expiry, job.application_status]);
  const expired = job.application_status === "verified" && !(expiry > now);
  const status = busy ? "checking" : expired ? "unchecked" : job.application_status || "unchecked";
  const detail = job.detail_url || job.source_url;
  async function act(report: boolean) {
    setBusy(true);
    setError("");
    try { await onCheck(job.id, report); }
    catch { setError("未能更新状态，请稍后重试。"); }
    finally { setBusy(false); }
  }

  async function confirm(value: string) {
    setBusy(true);
    setError("");
    try { await onConfirm(job.id, value || null); }
    catch { setError("个人确认未保存，请重试。"); }
    finally { setBusy(false); }
  }

  return <div className="application-links" data-status={status}>
    <strong role="status">{labels[status]}</strong>
    {status === "verified" && job.apply_url && <a href={job.apply_url} target="_blank" rel="noreferrer">打开申请入口 ↗</a>}
    {detail && /^https?:\/\//i.test(detail) && (status !== "verified" || detail !== job.apply_url) &&
      <a href={detail} target="_blank" rel="noreferrer">{job.detail_url ? "岗位详情" : "来源页面"} ↗</a>}
    <small>{busy ? "只检查入口，不提交资料" : expired ? "已超过 24 小时，请复验" : job.verification_reason || "尚未确认申请表"}</small>
    {job.verified_at && <small>上次检查 {new Date(job.verified_at).toLocaleString("zh-CN")}</small>}
    {job.source_url && <button className="text-button" disabled={busy || locked} onClick={() => act(false)}>{status === "unchecked" ? "验证入口" : "重新验证"}</button>}
    {detail && !["broken", "closed"].includes(status) && <button className="text-button" disabled={busy || locked} onClick={() => act(true)}>链接有误</button>}
    <label className="personal-check">个人确认
      <select aria-label="个人确认" disabled={busy || locked} value={job.personal_status || ""} onChange={e => confirm(e.target.value)}>
        <option value="">未记录</option><option value="form_seen">已见表单</option>
        <option value="applied">已投递</option><option value="closed">已下线</option>
        <option value="ineligible">资格不符</option>
      </select>
    </label>
    {job.personal_checked_at && <small>本人记录于 {new Date(job.personal_checked_at).toLocaleString("zh-CN")}，不影响匿名验证及投递进度。</small>}
    {error && <small role="alert">{error}</small>}
  </div>;
}
