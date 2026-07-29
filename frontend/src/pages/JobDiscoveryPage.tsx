import React, { useMemo, useState } from "react";

type Job = {
  id: string; title: string; company_name_raw?: string | null; city?: string | null;
  salary_text?: string | null; education?: string | null; experience?: string | null;
  skills: string[]; source_url?: string | null; status: string; review_status?: string;
  first_seen_at?: string | null;
};
type Target = { id: string; name: string; roles: string[]; cities: string[]; exclude_keywords: string[] };
type Company = { id: string; name: string; official_url?: string | null; career_url?: string | null; enabled: boolean };
type PlanStep = { id: string; label: string; status: string; result_count: number; requires_user_action: boolean; user_action_reason?: string | null; error?: string | null };
type Plan = { id: string; name: string; status: string; estimated_pages: number; steps: PlanStep[] };
type BrowserTask = { id: string; platform: string; status: string; page_number: number; captured_count: number; max_jobs: number; user_action_reason?: string | null; query?: Record<string, unknown> };

type Props = {
  jobs: Job[];
  targetJobs: { job_post_id: string }[];
  targets: Target[];
  companies: Company[];
  plans: Plan[];
  browserTasks: BrowserTask[];
  pairing: { token: string; server_url: string; expires_at: string } | null;
  draft: Record<string, string>;
  onDraft: (field: string, value: string) => void;
  source: { platformConnector: string; platformSearchUrl: string; searchBaseUrl: string };
  onSource: (field: string, value: string) => void;
  companyDraft: { name: string; officialUrl: string; careerUrl: string };
  onCompanyDraft: (field: string, value: string) => void;
  onSaveTarget: () => Promise<void>;
  onAddCompany: () => Promise<void>;
  onBuildPlan: () => Promise<void>;
  onRunPlan: (id: string) => Promise<void>;
  onPair: () => Promise<void>;
  onResumeTask: (id: string) => Promise<void>;
  onReview: (jobId: string, status: "inbox" | "ignored") => Promise<void>;
  onTarget: (jobId: string) => Promise<void>;
  onVersions: (jobId: string) => Promise<void>;
  onAdvancedImport: () => void;
};

const steps = ["确定方向", "选择来源", "执行搜集", "筛选结果"];
const platformCopy: Record<string, string> = { boss_browser: "BOSS 直聘", liepin_browser: "猎聘", zhaopin_browser: "智联招聘" };
const statusCopy: Record<string, string> = {
  pending: "等待开始", ready: "可以执行", running: "正在搜集", waiting_user: "需要你操作",
  completed: "已完成", partial_failed: "部分完成", failed: "执行失败", claimed: "扩展已接手",
};

export function JobDiscoveryPage(props: Props) {
  const [step, setStep] = useState(props.targets.length ? 2 : 1);
  const [inboxMode, setInboxMode] = useState<"inbox" | "ignored" | "all">("inbox");
  const [busy, setBusy] = useState("");
  const visibleJobs = useMemo(() => props.jobs.filter((job) => {
    if (inboxMode === "all") return true;
    return (job.review_status || "inbox") === inboxMode;
  }), [props.jobs, inboxMode]);
  const activePlan = props.plans[0];
  const jobTasks = props.browserTasks.filter((task) => task.platform !== "nowcoder");

  const run = async (key: string, action: () => Promise<void>, next?: number) => {
    setBusy(key);
    try { await action(); if (next) setStep(next); } finally { setBusy(""); }
  };

  return <section className="discovery-page page-enter">
    <header className="discovery-hero">
      <div><span className="eyebrow">岗位发现路线</span><h1>先找得准，再决定为谁认真准备</h1><p>系统负责规划来源、整理候选和记录变化；登录、验证码与最终选择始终由你确认。</p></div>
      <button className="secondary-button" onClick={props.onAdvancedImport}>导入已有链接或文件</button>
    </header>

    <nav className="collection-route" aria-label="岗位搜集步骤">
      {steps.map((label, index) => <button key={label} className={step === index + 1 ? "active" : step > index + 1 ? "done" : ""} onClick={() => setStep(index + 1)}><span>{step > index + 1 ? "✓" : index + 1}</span><strong>{label}</strong></button>)}
    </nav>

    {step === 1 && <div className="collection-sheet">
      <SheetLead index="01" title="这轮要找什么岗位" note="先保存一个可复用的求职目标，下一轮更新时不必重新填写。" />
      <div className="filter-grid guided-fields">
        <label>目标名称<input value={props.draft.name} onChange={(e: any) => props.onDraft("name", e.target.value)} /></label>
        <label>岗位方向<input value={props.draft.roles} onChange={(e: any) => props.onDraft("roles", e.target.value)} placeholder="Java 后端,服务端研发" /></label>
        <label>城市<input value={props.draft.cities} onChange={(e: any) => props.onDraft("cities", e.target.value)} placeholder="上海,杭州" /></label>
        <label>排除关键词<input value={props.draft.exclude} onChange={(e: any) => props.onDraft("exclude", e.target.value)} placeholder="外包,驻场,销售" /></label>
        <label>最低月薪（K）<input type="number" min="0" value={props.draft.salaryMin} onChange={(e: any) => props.onDraft("salaryMin", e.target.value)} /></label>
        <label>最高月薪（K）<input type="number" min="0" value={props.draft.salaryMax} onChange={(e: any) => props.onDraft("salaryMax", e.target.value)} /></label>
        <label>经验要求<input value={props.draft.experience} onChange={(e: any) => props.onDraft("experience", e.target.value)} placeholder="3-5 年" /></label>
        <label>学历要求<input value={props.draft.education} onChange={(e: any) => props.onDraft("education", e.target.value)} placeholder="本科" /></label>
        <label>行业<input value={props.draft.industries} onChange={(e: any) => props.onDraft("industries", e.target.value)} placeholder="AI,互联网" /></label>
        <label>工作方式<input value={props.draft.workModes} onChange={(e: any) => props.onDraft("workModes", e.target.value)} placeholder="现场,混合,远程" /></label>
      </div>
      {props.targets.length > 0 && <div className="saved-target"><span>当前目标</span><strong>{props.targets[0].name}</strong><small>{props.targets[0].roles.join("、")} · {props.targets[0].cities.join("、") || "不限城市"}</small></div>}
      <div className="sheet-actions"><button disabled={!props.draft.name.trim() || !props.draft.roles.trim() || busy === "target"} onClick={() => run("target", props.onSaveTarget, 2)}>{busy === "target" ? "正在保存…" : "保存并选择来源 →"}</button></div>
    </div>}

    {step === 2 && <div className="collection-sheet">
      <SheetLead index="02" title="这一轮从哪里找" note="公司官网和公开网页负责发现，已登录招聘平台补充即时岗位与薪资信息。" />
      <div className="source-deck">
        <SourceCard active title="公开网页搜索" meta="自动 · 公开页面" body="通过你配置的本地或自有搜索服务发现公司官网和岗位线索。" />
        <SourceCard active={props.companies.length > 0} title="公司招聘官网" meta={props.companies.length ? `${props.companies.length} 家公司` : "添加公司后启用"} body="优先保存官方 JD，并与招聘平台来源合并。" />
        {Object.entries(platformCopy).map(([id, label]) => <SourceCard key={id} active={props.source.platformConnector === id} title={label} meta="需要扩展与登录" body="扩展填写关键词；搜索条件、验证码和风控由你处理。" onClick={() => props.onSource("platformConnector", props.source.platformConnector === id ? "" : id)} />)}
      </div>
      <details className="company-builder"><summary>添加定向公司或调整搜索入口</summary><div className="filter-grid">
        <label>公司名称<input value={props.companyDraft.name} onChange={(e: any) => props.onCompanyDraft("name", e.target.value)} /></label>
        <label>官网<input value={props.companyDraft.officialUrl} onChange={(e: any) => props.onCompanyDraft("officialUrl", e.target.value)} placeholder="https://company.example" /></label>
        <label>招聘页（可选）<input value={props.companyDraft.careerUrl} onChange={(e: any) => props.onCompanyDraft("careerUrl", e.target.value)} placeholder="https://company.example/careers" /></label>
        <label>公开搜索服务<input value={props.source.searchBaseUrl} onChange={(e: any) => props.onSource("searchBaseUrl", e.target.value)} /></label>
        {props.source.platformConnector && <label>平台搜索页（可选）<input value={props.source.platformSearchUrl} onChange={(e: any) => props.onSource("platformSearchUrl", e.target.value)} placeholder="也可以让扩展填写关键词" /></label>}
      </div><button className="secondary-button" disabled={!props.companyDraft.name.trim()} onClick={() => run("company", props.onAddCompany)}>{busy === "company" ? "添加中…" : "添加公司"}</button></details>
      <div className="sheet-actions"><button className="secondary-button" onClick={() => setStep(1)}>← 返回目标</button><button disabled={!props.targets.length || busy === "plan"} onClick={() => run("plan", props.onBuildPlan, 3)}>{busy === "plan" ? "正在生成…" : "生成搜集方案 →"}</button></div>
    </div>}

    {step === 3 && <div className="collection-sheet">
      <SheetLead index="03" title="检查后开始搜集" note="执行前先看清楚将访问哪些来源；需要浏览器操作时，任务会停下来等你。" />
      {!activePlan ? <GuideEmpty title="还没有搜集方案" body="返回上一步选择来源并生成方案。" action="返回选择来源" onAction={() => setStep(2)} /> : <>
        <div className="plan-ticket"><div><span>{statusCopy[activePlan.status] || activePlan.status}</span><h3>{activePlan.name}</h3><p>{activePlan.steps.length} 个来源步骤 · 最多访问约 {activePlan.estimated_pages} 页</p></div><button disabled={busy === "execute" || activePlan.status === "running"} onClick={() => run("execute", () => props.onRunPlan(activePlan.id))}>{busy === "execute" ? "正在启动…" : "开始搜集"}</button></div>
        <div className="run-ledger">{activePlan.steps.map((item, index) => <article key={item.id}><span>{String(index + 1).padStart(2, "0")}</span><div><strong>{item.label}</strong><small>{statusCopy[item.status] || item.status} · 已找到 {item.result_count} 个结果</small>{item.requires_user_action && <p>需要你操作：{humanReason(item.user_action_reason)}</p>}{item.error && <p>{item.error}</p>}</div></article>)}</div>
        {props.source.platformConnector && <div className="extension-check"><div><strong>浏览器扩展准备</strong><p>加载项目里的 browser-extension 文件夹，在 {platformCopy[props.source.platformConnector]} 登录后执行任务。</p></div><button className="secondary-button" onClick={() => run("pair", props.onPair)}>{props.pairing ? "重新生成配对码" : "生成配对码"}</button></div>}
        {props.pairing && <div className="pairing-slip"><span>本地 API：{props.pairing.server_url}</span><code>{props.pairing.token}</code><small>复制到扩展弹窗；此配对码只在本机使用，有效期至 {props.pairing.expires_at.slice(0, 10)}。</small></div>}
        {jobTasks.map((task) => <article className="browser-action" key={task.id}><div><strong>{platformCopy[`${task.platform}_browser`] || task.platform} · {statusCopy[task.status] || task.status}</strong><p>第 {task.page_number || 0} 页 · 已保存 {task.captured_count}/{task.max_jobs}</p>{task.user_action_reason && <small>下一步：{humanReason(task.user_action_reason)}</small>}</div>{task.status === "waiting_user" && <button onClick={() => run(task.id, () => props.onResumeTask(task.id))}>{busy === task.id ? "恢复中…" : "我已处理，继续"}</button>}</article>)}
        <div className="sheet-actions"><button className="secondary-button" onClick={() => setStep(2)}>← 调整来源</button><button onClick={() => setStep(4)}>查看候选岗位 →</button></div>
      </>}
    </div>}

    {step === 4 && <div className="collection-sheet inbox-sheet">
      <SheetLead index="04" title="候选岗位收件箱" note="采集结果先在这里等待判断；只有真正想争取的岗位才进入目标岗位。" />
      <div className="inbox-toolbar"><div className="mode-switch"><button className={inboxMode === "inbox" ? "active" : ""} onClick={() => setInboxMode("inbox")}>待筛选 {props.jobs.filter(j => (j.review_status || "inbox") === "inbox").length}</button><button className={inboxMode === "ignored" ? "active" : ""} onClick={() => setInboxMode("ignored")}>已忽略 {props.jobs.filter(j => j.review_status === "ignored").length}</button><button className={inboxMode === "all" ? "active" : ""} onClick={() => setInboxMode("all")}>全部 {props.jobs.length}</button></div><button className="secondary-button" onClick={() => setStep(3)}>更新岗位</button></div>
      <div className="candidate-list">{visibleJobs.map((job) => {
        const isTarget = props.targetJobs.some((item) => item.job_post_id === job.id);
        return <article key={job.id} className={job.review_status === "ignored" ? "ignored" : ""}><div className="candidate-source"><span>{job.status === "updated" ? "有更新" : "新发现"}</span><small>{job.first_seen_at?.slice(0, 10) || "本地收录"}</small></div><div className="candidate-main"><span className="eyebrow">{job.company_name_raw || "公司待确认"}</span><h3>{job.title}</h3><p>{[job.city, job.salary_text, job.experience, job.education].filter(Boolean).join(" · ") || "岗位条件待整理"}</p><div className="tags">{job.skills.slice(0, 6).map(skill => <span key={skill}>{skill}</span>)}</div></div><div className="candidate-actions"><button disabled={isTarget} onClick={() => run(job.id, () => props.onTarget(job.id))}>{isTarget ? "已加入目标" : "加入目标岗位"}</button>{job.review_status === "ignored" ? <button className="link-button" onClick={() => run(`${job.id}-restore`, () => props.onReview(job.id, "inbox"))}>放回收件箱</button> : <button className="link-button" onClick={() => run(`${job.id}-ignore`, () => props.onReview(job.id, "ignored"))}>暂不考虑</button>}<button className="link-button" onClick={() => props.onVersions(job.id)}>查看来源变化</button>{job.source_url && <a href={job.source_url} target="_blank" rel="noreferrer">查看原岗位 ↗</a>}</div></article>;
      })}{!visibleJobs.length && <GuideEmpty title={inboxMode === "inbox" ? "收件箱已经处理完了" : "这里还没有岗位"} body={inboxMode === "inbox" ? "可以回到执行搜集，获取这一轮的新岗位。" : "切换到全部岗位查看已有档案。"} action="返回搜集" onAction={() => setStep(3)} />}</div>
    </div>}
  </section>;
}

function SheetLead({ index, title, note }: { index: string; title: string; note: string }) { return <header className="sheet-lead"><span>{index}</span><div><h2>{title}</h2><p>{note}</p></div></header>; }
function SourceCard({ active, title, meta, body, onClick }: { active: boolean; title: string; meta: string; body: string; onClick?: () => void }) { const Tag: any = onClick ? "button" : "div"; return <Tag className={`source-card ${active ? "active" : ""}`} onClick={onClick}><span>{active ? "✓ 已选择" : "可选"}</span><h3>{title}</h3><small>{meta}</small><p>{body}</p></Tag>; }
function GuideEmpty({ title, body, action, onAction }: { title: string; body: string; action: string; onAction: () => void }) { return <div className="guide-empty"><strong>{title}</strong><p>{body}</p><button className="secondary-button" onClick={onAction}>{action}</button></div>; }
function humanReason(reason?: string | null) { const copy: Record<string, string> = { login_required: "请先登录平台", captcha_required: "请完成页面验证码", risk_control: "请在页面完成安全验证", condition_confirmation: "请检查筛选条件并执行搜索", layout_changed: "页面结构发生变化，请确认当前页面" }; return reason ? copy[reason] || reason : "请检查平台页面"; }
