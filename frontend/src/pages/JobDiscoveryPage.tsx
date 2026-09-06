import React, { useMemo, useState } from "react";

type Job = {
  id: string; title: string; company_name_raw?: string | null; city?: string | null;
  salary_text?: string | null; education?: string | null; experience?: string | null;
  job_type?: string | null;
  skills: string[]; source_url?: string | null; status: string; review_status?: string;
  first_seen_at?: string | null; description?: string;
};
type Direction = {
  id: string; name: string; company_preferences: string[]; roles: string[]; role_aliases: string[];
  cities: string[]; locked_keywords: string[]; exclude_keywords: string[]; search_mode: string;
  candidate_types?: string[]; experiences?: string[];
};
type Company = {
  id: string; target_id?: string | null; name: string; aliases: string[];
  official_url?: string | null; career_url?: string | null; fit_reason?: string | null;
  fit_score: number; discovery_status: string; stored_job_count: number;
  career_access: "public" | "login_required" | "mixed" | "unknown";
  last_error?: string | null;
};
type PlanStep = { id: string; label: string; status: string; result_count: number; requires_user_action: boolean; user_action_reason?: string | null; error?: string | null };
type Plan = { id: string; name: string; status: string; estimated_pages: number; steps: PlanStep[] };
type BrowserTask = { id: string; platform: string; status: string; page_number: number; captured_count: number; max_jobs: number; user_action_reason?: string | null };
type PairingStatus = { state: "not_configured" | "waiting_verification" | "connected"; pairing_id?: string | null; last_seen_at?: string | null; expires_at?: string | null };
type Recommendation = {
  job: Job; relevance_level: "strong" | "possible" | "weak" | "conflict";
  priority_rank: number; priority_label: string;
  reasons: string[]; conflicts: string[]; feedback_effects: string[];
  freshness: { status: string; label: string; days_old?: number | null };
  duplicate: { possible: boolean; related_job_ids: string[]; reason?: string | null };
};

type Props = {
  jobs: Job[];
  recommendations: Recommendation[];
  recommendationSummary: { direction_matched_count: number; exclusion_counts: Record<string, number> };
  learnedFeedbackCount: number;
  targetJobs: { job_post_id: string }[];
  targets: Direction[];
  activeDirectionId: string;
  companies: Company[];
  plans: Plan[];
  browserTasks: BrowserTask[];
  pairing: { token: string; server_url: string; expires_at?: string | null } | null;
  pairingStatus: PairingStatus;
  busy: boolean;
  discoveringCompanies: boolean;
  clearing: boolean;
  onStartDaily: (targetId: string) => Promise<void>;
  onRefreshCompanyJobs: (targetId: string) => Promise<void>;
  onDiscoverCompanies: (targetId: string) => Promise<void>;
  onPair: () => Promise<void>;
  onClearJobs: () => Promise<void>;
  onDisconnect: () => Promise<void>;
  onResumeTask: (id: string) => Promise<void>;
  onReview: (jobId: string, status: "inbox" | "ignored", reason?: string) => Promise<void>;
  onTarget: (jobId: string) => Promise<void>;
  onVersions: (jobId: string) => Promise<void>;
  onDirections: () => void;
  onAdvancedImport: () => void;
};

const ignoreReasons = ["方向不符", "薪资不符", "城市不符", "经验要求不符", "公司不考虑", "岗位已失效"];
const statusCopy: Record<string, string> = { ready: "等待浏览器", running: "正在执行", waiting_user: "需要你确认", completed: "已完成", partial_failed: "部分失败", failed: "执行失败", draft: "尚未执行" };

export function JobDiscoveryPage(props: Props) {
  const [mode, setMode] = useState<"inbox" | "all" | "ignored">("inbox");
  const [ignoring, setIgnoring] = useState("");
  const [working, setWorking] = useState("");
  const [copied, setCopied] = useState("");
  const direction = props.targets.find(item => item.id === props.activeDirectionId) || props.targets[0];
  const hasCompanyPreference = Boolean(direction?.company_preferences.length);
  const directionCompanies = useMemo(() => props.companies.filter(item => !item.target_id || item.target_id === direction?.id), [props.companies, direction?.id]);
  const collectableCompanies = useMemo(() => directionCompanies.filter(company => Boolean(company.career_url)), [directionCompanies]);
  const websiteOnlyCompanies = useMemo(() => directionCompanies.filter(company => !company.career_url && Boolean(company.official_url)), [directionCompanies]);
  const companyJobGroups = useMemo(() => collectableCompanies.map(company => {
    const allRecommendations = props.recommendations.filter(item => officialCompanyJobMatches(item.job, company));
    return { company, storedJobCount: company.stored_job_count, matchingJobCount: allRecommendations.length, recommendations: allRecommendations.slice(0, 5) };
  }), [collectableCompanies, props.recommendations]);
  const groupedJobIds = useMemo(() => new Set(companyJobGroups.flatMap(group => group.recommendations.map(item => item.job.id))), [companyJobGroups]);
  const visible = useMemo(() => mode === "inbox" ? props.recommendations.map(item => item.job).filter(job => !groupedJobIds.has(job.id)) : props.jobs.filter(job => mode === "all" || (job.review_status || "inbox") === mode), [props.jobs, props.recommendations, mode, groupedJobIds]);
  const recommendationByJob = useMemo(() => new Map(props.recommendations.map(item => [item.job.id, item])), [props.recommendations]);
  const waitingTasks = props.browserTasks.filter(task => task.status === "waiting_user");
  const readyTasks = props.browserTasks.filter(task => task.status === "ready");
  const browserConnected = props.pairingStatus.state === "connected";
  const isSafari = typeof navigator !== "undefined"
    && /Safari/i.test(navigator.userAgent)
    && !/(Chrome|Chromium|CriOS|Edg)/i.test(navigator.userAgent);
  const queuedCompanies = directionCompanies.filter(company => Boolean(company.career_url) && ["suggested", "searching"].includes(company.discovery_status));

  const run = async (key: string, action: () => Promise<void>) => {
    setWorking(key);
    try { await action(); } finally { setWorking(""); }
  };
  const copy = async (value: string, field: string) => {
    await navigator.clipboard.writeText(value);
    setCopied(field);
    window.setTimeout(() => setCopied(""), 1600);
  };

  return (
    <section className="recommendation-page page-enter">
      <header className="recommendation-hero">
        <div><span className="eyebrow">岗位推荐</span><h1>{direction ? direction.name : "从岗位开始"}</h1><p>{direction ? `${direction.roles.join(" · ")}${direction.cities.length ? ` · ${direction.cities.join("、")}` : ""}` : "设置方向后，开始收集和筛选岗位。"}</p></div>
        <div className="recommendation-run">
          {direction ? <><span>{props.recommendations.length} 个匹配岗位</span><button disabled={props.busy} onClick={() => props.onStartDaily(direction.id)}>{props.busy ? "检索中…" : "更新岗位"}</button><button className="text-button" onClick={props.onDirections}>编辑方向</button></> : <button onClick={props.onDirections}>设置方向</button>}
        </div>
      </header>

      {(waitingTasks.length > 0 || readyTasks.length > 0) && <section className="human-action-strip"><div><span>{waitingTasks.length + readyTasks.length}</span><p><strong>{waitingTasks.length ? "需要你完成平台确认" : "平台任务已就绪"}</strong><small>{waitingTasks.length ? "登录或完成验证码后，点击继续。" : browserConnected ? "打开招聘平台后，在扩展中执行任务。" : "连接浏览器扩展后即可执行。"}</small></p></div><div>{waitingTasks.map(task => <button key={task.id} onClick={() => props.onResumeTask(task.id)}>{platformName(task.platform)}：继续</button>)}</div></section>}

      <div className="recommendation-toolbar">
        <nav>{(["inbox", "all", "ignored"] as const).map(item => <button key={item} className={mode === item ? "active" : ""} onClick={() => setMode(item)}>{item === "inbox" ? `推荐 ${visible.length}` : item === "all" ? `全部 ${props.jobs.length}` : `已忽略 ${props.jobs.filter(job => job.review_status === "ignored").length}`}</button>)}</nav>
        {props.jobs.length > 0 && <button className="text-button danger-button" disabled={props.clearing} onClick={props.onClearJobs}>{props.clearing ? "清空中…" : "清空岗位库"}</button>}
      </div>
      <details className="company-discovery-board" id="company-entry-table">
        <summary><span><strong>公司官网岗位库</strong><small>{collectableCompanies.length} 家已接入 · {companyJobGroups.reduce((sum, group) => sum + group.storedJobCount, 0)} 个已入库</small></span><em>展开管理</em></summary>
        <section>
        <header>
          <div><h2>公司招聘官网</h2><p>只收录公司自有招聘页面；匹配岗位会进入上方推荐。</p></div>
          <div className="company-discovery-actions">
            <button disabled={!direction || props.discoveringCompanies || props.busy} onClick={() => direction && (directionCompanies.length ? props.onRefreshCompanyJobs(direction.id) : hasCompanyPreference ? props.onDiscoverCompanies(direction.id) : props.onDirections())}>{props.busy ? "检索中…" : props.discoveringCompanies ? "生成中…" : !hasCompanyPreference ? "设置公司偏好" : directionCompanies.length ? "更新官网岗位" : "生成公司池"}</button>
            {direction && directionCompanies.length > 0 && hasCompanyPreference && <button className="text-button" disabled={props.discoveringCompanies} onClick={() => props.onDiscoverCompanies(direction.id)}>更新公司池</button>}
          </div>
        </header>
        {collectableCompanies.length > 0 ? <><div className="company-list-heading"><div><strong>可直接检索岗位</strong><small>{collectableCompanies.length} 家 · 已通过真实岗位采集验证</small></div></div><div className="company-table-wrap"><table className="company-entry-table">
          <thead><tr><th>公司</th><th>目标相关性</th><th>招聘入口</th><th>访问方式</th><th>已入库岗位</th></tr></thead>
          <tbody>{companyJobGroups.map(({ company, storedJobCount, matchingJobCount, recommendations }) => <tr key={company.id}>
            <td><strong>{company.name}</strong><small>{company.fit_reason || "符合当前目标方向"}</small></td>
            <td><span className="company-fit-score">{Math.round(company.fit_score)}%</span></td>
            <td>{company.career_url ? <a href={company.career_url} target="_blank" rel="noreferrer">{company.career_access === "login_required" ? "登录招聘官网" : "打开招聘官网"} ↗</a> : company.official_url ? <a href={company.official_url} target="_blank" rel="noreferrer">打开公司官网 ↗</a> : <span className={`verification-state ${company.discovery_status}`}>{companyStatus(company.discovery_status)}{company.last_error && <small>{friendlyCompanyError(company.last_error)}</small>}</span>}</td>
            <td><span className={`access-badge ${company.career_access}`}>{accessLabel(company.career_access)}</span></td>
            <td><strong>{storedJobCount}</strong><small> 个已入库 · {matchingJobCount} 个符合当前条件</small></td>
          </tr>)}</tbody>
        </table></div></> : !directionCompanies.length && <div className="company-discovery-empty"><strong>还没有按这个方向生成公司池</strong>{direction?.company_preferences.length ? <p>准备按“{direction.company_preferences.join("、")}”结合岗位、城市和简历能力挑选公司，再核对招聘官网。</p> : <p>先填写目标公司偏好：既可以是“互联网大厂、AI 创业公司”，也可以直接填写“小红书、字节跳动”。</p>}<button className="secondary-button" onClick={props.onDirections}>{direction?.company_preferences.length ? "检查公司偏好" : "去填写公司偏好"}</button></div>}
        {websiteOnlyCompanies.length > 0 && <section className="website-only-companies"><header><div><strong>仅推荐招聘官网</strong><small>{websiteOnlyCompanies.length} 家 · 尚未稳定取得真实岗位详情</small></div><p>这些入口可以手动浏览，但不会显示“0 个岗位”，也不会混入自动采集结果。</p></header><div className="website-only-grid">{websiteOnlyCompanies.map(company => <article key={company.id}><div><strong>{company.name}</strong><small>{company.fit_reason || "符合当前目标方向"}</small></div><a href={company.official_url!} target="_blank" rel="noreferrer">访问招聘官网 ↗</a></article>)}</div></section>}
        </section>
      </details>

      {companyJobGroups.some(group => group.recommendations.length) && <section className="company-job-results" id="company-job-results">
        <header><span className="eyebrow">第二步 · 官网岗位匹配</span><h2>每家公司最相关的岗位</h2><p>根据方向、简历技能、地点、薪资、学历和经验综合排序，每家公司只保留前 5 个。</p></header>
        {companyJobGroups.filter(group => group.recommendations.length).map(group => <article className="company-job-group" key={group.company.id}>
          <div className="company-job-group-title"><div><h3>{group.company.name}</h3><small>{group.recommendations.length} 个高相关岗位</small></div>{group.company.career_url && <a href={group.company.career_url} target="_blank" rel="noreferrer">进入招聘官网 ↗</a>}</div>
          <div>{group.recommendations.map(item => <a className="company-job-row" href={item.job.source_url || group.company.career_url || "#"} target="_blank" rel="noreferrer" key={item.job.id}>
            <span><strong>#{item.priority_rank} {item.job.title}</strong><small>{[item.job.city, item.job.salary_text, item.job.experience].filter(Boolean).join(" · ") || "条件待核对"}</small></span>
            <span><em>{levelName(item.relevance_level)}</em><small>{item.reasons[0] || "方向相关"}</small></span>
          </a>)}</div>
        </article>)}
      </section>}

      {readyTasks.length > 0 && <details className={`browser-execution-guide ${browserConnected ? "connected" : "setup"}`}>
        <summary>招聘平台任务：{readyTasks.length} 个待执行</summary>
        {browserConnected ? <>
          <header><span className="connection-lamp">●</span><div><small>浏览器扩展已连接</small><h2>现在直接执行，不再填写口令</h2><p>{props.pairingStatus.last_seen_at ? `最近连接：${new Date(props.pairingStatus.last_seen_at).toLocaleString("zh-CN")}` : "连接凭证已保存在扩展本地。"}</p></div></header>
          <ol><li><span>1</span><div><strong>打开并登录招聘平台</strong><small>{Array.from(new Set(readyTasks.map(task => platformName(task.platform)))).join("、")}</small></div></li><li><span>2</span><div><strong>点击扩展里的“执行下一个任务”</strong><small>扩展会领取这里排好的任务；遇到验证码或风控会停下来等你。</small></div></li></ol>
        </> : isSafari ? <>
          <header><span className="connection-lamp">!</span><div><small>当前浏览器不能运行项目扩展</small><h2>请用 Chrome 或 Edge 打开本地应用</h2><p>这份扩展是 Chromium Manifest V3 扩展，Safari 无法直接加载。招聘官网表格仍可在 Safari 查看，但动态官网采集需要在 Chrome/Edge 中执行。</p></div></header>
          <ol><li><span>1</span><div><strong>用 Chrome/Edge 打开当前地址</strong><small>{window.location.href}</small></div></li><li><span>2</span><div><strong>加载项目 browser-extension 文件夹</strong><small>连接成功后，当前排队任务会继续保留，不需要重新检索。</small></div></li></ol>
        </> : <>
          <header><span className="connection-lamp">1×</span><div><small>仅首次设置</small><h2>连接一次，以后直接执行</h2><p>连接口令只用于授权本机扩展，不是招聘平台账号或密码。</p></div></header>
          {props.pairing ? <div className="pairing-once">
            <div><span>本地 API</span><code>{props.pairing.server_url}</code><button className="text-button" onClick={() => copy(props.pairing!.server_url, "server")}>{copied === "server" ? "已复制" : "复制"}</button></div>
            <div><span>扩展连接口令</span><code>{props.pairing.token}</code><button className="text-button" onClick={() => copy(props.pairing!.token, "token")}>{copied === "token" ? "已复制" : "复制"}</button></div>
            <p>打开扩展，把以上两项粘贴进去并点击“保存并验证”。验证成功后会长期保存在扩展本地。</p>
          </div> : <div className="pairing-start"><p>{props.pairingStatus.state === "waiting_verification" ? "之前生成的口令只显示一次，且尚未验证。请生成一个新口令完成首次连接。" : "扩展尚未连接。完成一次设置后，后续搜索不再出现这一步。"}</p><button disabled={working === "pair"} onClick={() => run("pair", props.onPair)}>{working === "pair" ? "正在生成…" : "开始一次性连接"}</button></div>}
        </>}
      </details>}

      <div className="recommendation-list">
        {visible.map(job => {
          const target = props.targetJobs.some(item => item.job_post_id === job.id);
          const recommendation = recommendationByJob.get(job.id);
          const reasons = recommendation?.reasons || recommendationReasons(job, direction);
          const conflicts = recommendation?.conflicts || conflictReasons(job, direction);
          const level = recommendation?.relevance_level || (conflicts.length ? "conflict" : reasons.length >= 2 ? "strong" : "possible");
          return <article className={`recommendation-card ${job.review_status === "ignored" ? "ignored" : ""}`} key={job.id}>
            <div className="recommendation-rank">{recommendation && <strong>#{recommendation.priority_rank} · {recommendation.priority_label}</strong>}<span className={level}>{levelName(level)}</span><small>{recommendation?.freshness.label || job.first_seen_at?.slice(0, 10) || "本地收录"}</small>{recommendation?.duplicate.possible && <em>可能重复</em>}</div>
            <div className="recommendation-main">
              <span className="eyebrow">{job.company_name_raw || "公司待确认"}</span><h2>{job.title}</h2><p className="job-meta">{[job.city, job.salary_text, job.experience, job.education].filter(Boolean).join(" · ") || "岗位条件待整理"}</p>
              {reasons.length > 0 && <div className="reason-box"><strong>匹配</strong>{reasons.slice(0, 2).map(item => <span key={item}>✓ {item}</span>)}</div>}
              {conflicts.length > 0 && <div className="conflict-box"><strong>需要确认</strong>{conflicts.map(item => <span key={item}>! {item}</span>)}</div>}
              {recommendation?.feedback_effects.length ? <div className="feedback-box"><strong>参考了你的选择</strong>{recommendation.feedback_effects.map(item => <span key={item}>↳ {item}</span>)}</div> : null}
              {recommendation?.duplicate.possible && <p className="duplicate-note">{recommendation.duplicate.reason}，已找到 {recommendation.duplicate.related_job_ids.length} 条相似记录。</p>}
              <div className="tags">{job.skills.slice(0, 8).map(skill => <span key={skill}>{skill}</span>)}</div>
            </div>
            <div className="recommendation-actions">
              <button disabled={target || working === job.id} onClick={() => run(job.id, () => props.onTarget(job.id))}>{working === job.id ? "处理中…" : target ? "已加入重点" : "加入重点"}</button>
              {job.review_status === "ignored" ? <button className="secondary-button" onClick={() => props.onReview(job.id, "inbox")}>恢复</button> : <button className="secondary-button" onClick={() => setIgnoring(ignoring === job.id ? "" : job.id)}>忽略</button>}
              {job.source_url && <a href={job.source_url} target="_blank" rel="noreferrer">打开原岗位 ↗</a>}
              <button className="text-button" onClick={() => props.onVersions(job.id)}>来源记录</button>
            </div>
            {ignoring === job.id && <div className="ignore-reasons"><span>为什么不合适？</span>{ignoreReasons.map(reason => <button key={reason} onClick={() => run(`ignore-${job.id}`, async () => { await props.onReview(job.id, "ignored", reason); setIgnoring(""); })}>{reason}</button>)}<button onClick={() => setIgnoring("")}>取消</button></div>}
          </article>;
        })}
        {!visible.length && <div className="recommendation-empty"><strong>{mode === "inbox" ? "这一批已经判断完了" : "这里还没有岗位"}</strong><p>{direction ? "可以再运行一次今日搜索，系统会继续寻找新的岗位。" : "先设置一个求职方向。"}</p>{direction ? <button onClick={() => props.onStartDaily(direction.id)}>再找一批</button> : <button onClick={props.onDirections}>设置方向</button>}</div>}
      </div>

      <details className="advanced-operations">
        <summary>高级运行详情与手动工具</summary>
        <div className="advanced-grid">
          <section><span className="eyebrow">浏览器连接</span><h3>{browserConnected ? "扩展已连接" : props.pairingStatus.state === "waiting_verification" ? "等待首次验证" : "扩展未连接"}</h3><p>{browserConnected ? "连接会长期保存在扩展本地。只有重装扩展、清除扩展数据或主动解除时才需要重新连接。" : "这里只处理首次连接；正常执行任务不需要再回来填写口令。"}</p>{browserConnected ? <button className="text-button danger-button" disabled={working === "disconnect"} onClick={() => run("disconnect", props.onDisconnect)}>{working === "disconnect" ? "正在解除…" : "解除浏览器连接"}</button> : <button className="secondary-button" disabled={working === "pair"} onClick={() => run("pair", props.onPair)}>{working === "pair" ? "正在生成…" : props.pairingStatus.state === "waiting_verification" ? "生成新的连接口令" : "开始一次性连接"}</button>}{props.pairing && !browserConnected && <div className="advanced-pairing-token"><small>扩展连接口令（仅本次显示）</small><code>{props.pairing.token}</code></div>}</section>
          <section><span className="eyebrow">最近运行</span>{props.plans.slice(0, 3).map(plan => <div className="plan-compact" key={plan.id}><strong>{plan.name}</strong><span>{statusCopy[plan.status] || plan.status}</span><small>{plan.steps.reduce((sum, step) => sum + step.result_count, 0)} 条结果 · {plan.steps.length} 个内部步骤</small></div>)}{!props.plans.length && <p>还没有运行记录。</p>}</section>
          <section><span className="eyebrow">手动导入</span><h3>补充特殊来源</h3><p>用于公开链接、公司官网、文本或文件等无法自动覆盖的资料。</p><button className="secondary-button" onClick={props.onAdvancedImport}>打开高级导入</button></section>
        </div>
      </details>
    </section>
  );
}

function recommendationReasons(job: Job, direction?: Direction): string[] {
  if (!direction) return [];
  const haystack = `${job.title} ${job.skills.join(" ")} ${job.description || ""}`.toLowerCase();
  const result: string[] = [];
  const role = direction.roles.find(item => haystack.includes(item.toLowerCase()));
  const keyword = direction.locked_keywords.find(item => haystack.includes(item.toLowerCase()));
  if (role) result.push(`岗位名称或描述命中核心方向“${role}”`);
  if (keyword) result.push(`包含你锁定的关键词“${keyword}”`);
  if (direction.cities.length && job.city && direction.cities.some(city => job.city!.includes(city))) result.push(`工作地点符合“${job.city}”`);
  return result.slice(0, 3);
}

function conflictReasons(job: Job, direction?: Direction): string[] {
  if (!direction) return [];
  const haystack = `${job.title} ${job.description || ""}`.toLowerCase();
  const result = direction.exclude_keywords.filter(item => haystack.includes(item.toLowerCase())).map(item => `命中排除词“${item}”`);
  if (direction.cities.length && job.city && !direction.cities.some(city => job.city!.includes(city))) result.push(`地点“${job.city}”不在目标城市中`);
  return result.slice(0, 3);
}

function modeName(mode: string) { return mode === "strict" ? "严格搜索" : mode === "explore" ? "探索搜索" : "平衡搜索"; }
function levelName(level: string) { return ({ strong: "较相关", possible: "可看看", weak: "相关较弱", conflict: "存在冲突" } as Record<string, string>)[level] || level; }
function platformName(value: string) { return ({ boss: "BOSS 直聘", boss_browser: "BOSS 直聘", liepin: "猎聘", liepin_browser: "猎聘", zhaopin: "智联招聘", zhaopin_browser: "智联招聘", nowcoder: "牛客" } as Record<string, string>)[value] || value; }
function companyMatches(value: string | null | undefined, company: Company) {
  const normalize = (text: string) => text.toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]/g, "").replace(/(有限责任公司|股份有限公司|有限公司|集团)$/g, "");
  const jobCompany = normalize(value || "");
  return Boolean(jobCompany) && [company.name, ...company.aliases].some(name => {
    const candidate = normalize(name);
    return candidate && (jobCompany.includes(candidate) || candidate.includes(jobCompany));
  });
}

function officialCompanyJobMatches(job: Job, company: Company) {
  if (!companyMatches(job.company_name_raw, company) || !job.source_url || !company.career_url) return false;
  try {
    const sourceHost = new URL(job.source_url).hostname.toLowerCase();
    const careerHost = new URL(company.career_url).hostname.toLowerCase();
    const aliases: Record<string, string[]> = {
      "careers.tencent.com": ["join.qq.com"], "join.qq.com": ["careers.tencent.com"],
      "zhaopin.kuaishou.cn": ["campus.kuaishou.cn"], "campus.kuaishou.cn": ["zhaopin.kuaishou.cn"],
      "hr.xiaomi.com": ["xiaomi.jobs.f.mioffice.cn"], "xiaomi.jobs.f.mioffice.cn": ["hr.xiaomi.com"],
      "career.vivo.com": ["hr-campus.vivo.com"], "hr-campus.vivo.com": ["career.vivo.com"],
      "join.yuewen.com": ["yuewen.zhiye.com"], "yuewen.zhiye.com": ["join.yuewen.com"],
    };
    return [careerHost, ...(aliases[careerHost] || [])].some(host => sourceHost === host || sourceHost.endsWith(`.${host}`));
  } catch {
    return false;
  }
}
function companyStatus(value: string) { return ({ suggested: "官网候选待验证", searching: "正在核对", verified: "已确认", unverified: "未找到可信入口", failed: "本轮检索失败" } as Record<string, string>)[value] || value; }
function accessLabel(value: Company["career_access"]) { return ({ public: "可直接浏览", login_required: "需要登录", mixed: "部分需登录", unknown: "待确认" } as Record<string, string>)[value]; }
function friendlyCompanyError(value: string) {
  if (/connection refused|Errno 61/i.test(value)) return "本地搜索服务未启动，系统将尝试公网备用搜索";
  if (/公开搜索不可用/.test(value)) return "本地与公网备用搜索均不可用，请检查网络后重试";
  return value.length > 80 ? `${value.slice(0, 80)}…` : value;
}
