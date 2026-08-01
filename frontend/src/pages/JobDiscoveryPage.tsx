import React, { useMemo, useState } from "react";

type Job = {
  id: string; title: string; company_name_raw?: string | null; city?: string | null;
  salary_text?: string | null; education?: string | null; experience?: string | null;
  skills: string[]; source_url?: string | null; status: string; review_status?: string;
  first_seen_at?: string | null; description?: string;
};
type Direction = { id: string; name: string; roles: string[]; cities: string[]; locked_keywords: string[]; exclude_keywords: string[]; search_mode: string };
type PlanStep = { id: string; label: string; status: string; result_count: number; requires_user_action: boolean; user_action_reason?: string | null; error?: string | null };
type Plan = { id: string; name: string; status: string; estimated_pages: number; steps: PlanStep[] };
type BrowserTask = { id: string; platform: string; status: string; page_number: number; captured_count: number; max_jobs: number; user_action_reason?: string | null };
type Recommendation = {
  job: Job; relevance_level: "strong" | "possible" | "weak" | "conflict";
  reasons: string[]; conflicts: string[]; feedback_effects: string[];
  freshness: { status: string; label: string; days_old?: number | null };
  duplicate: { possible: boolean; related_job_ids: string[]; reason?: string | null };
};

type Props = {
  jobs: Job[];
  recommendations: Recommendation[];
  learnedFeedbackCount: number;
  targetJobs: { job_post_id: string }[];
  targets: Direction[];
  activeDirectionId: string;
  plans: Plan[];
  browserTasks: BrowserTask[];
  pairing: { token: string; server_url: string; expires_at: string } | null;
  busy: boolean;
  onStartDaily: (targetId: string) => Promise<void>;
  onPair: () => Promise<void>;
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
  const direction = props.targets.find(item => item.id === props.activeDirectionId) || props.targets[0];
  const visible = useMemo(() => mode === "inbox" ? props.recommendations.map(item => item.job) : props.jobs.filter(job => mode === "all" || (job.review_status || "inbox") === mode), [props.jobs, props.recommendations, mode]);
  const recommendationByJob = useMemo(() => new Map(props.recommendations.map(item => [item.job.id, item])), [props.recommendations]);
  const waitingTasks = props.browserTasks.filter(task => task.status === "waiting_user");
  const readyTasks = props.browserTasks.filter(task => task.status === "ready");

  const run = async (key: string, action: () => Promise<void>) => {
    setWorking(key);
    try { await action(); } finally { setWorking(""); }
  };

  return (
    <section className="recommendation-page page-enter">
      <header className="recommendation-hero">
        <div><span className="eyebrow">岗位推荐</span><h1>你只需要判断：想不想继续了解</h1><p>搜索词、来源安排和去重在后台完成。推荐理由是初步判断，原岗位和来源始终可以打开核对。</p></div>
        <div className="recommendation-run">
          {direction ? <><span>当前方向</span><strong>{direction.name}</strong><small>{direction.roles.join(" · ")} · {modeName(direction.search_mode)}</small><button disabled={props.busy} onClick={() => props.onStartDaily(direction.id)}>{props.busy ? "正在安排…" : "再找一批岗位"}</button><button className="text-button" onClick={props.onDirections}>调整方向</button></> : <><strong>还没有求职方向</strong><small>先确认核心岗位词，系统才知道应该找什么。</small><button onClick={props.onDirections}>设置方向</button></>}
        </div>
      </header>

      {(waitingTasks.length > 0 || readyTasks.length > 0) && <section className="human-action-strip"><div><span>{waitingTasks.length + readyTasks.length}</span><p><strong>{waitingTasks.length ? "已登录平台需要你确认" : "浏览器任务已经排好队"}</strong><small>{waitingTasks.length ? "在平台完成登录、验证码或搜索确认，然后从这里恢复。" : "打开对应招聘平台，再从本地扩展点击“执行下一个任务”。"}</small></p></div><div>{waitingTasks.map(task => <button key={task.id} onClick={() => props.onResumeTask(task.id)}>{platformName(task.platform)}：我已处理</button>)}{readyTasks.length > 0 && <button className="secondary-button" onClick={props.onPair}>{props.pairing ? "重新生成配对码" : "连接浏览器扩展"}</button>}</div></section>}

      <div className="recommendation-toolbar">
        <nav>{(["inbox", "all", "ignored"] as const).map(item => <button key={item} className={mode === item ? "active" : ""} onClick={() => setMode(item)}>{item === "inbox" ? `待判断 ${props.jobs.filter(job => (job.review_status || "inbox") === "inbox").length}` : item === "all" ? `全部 ${props.jobs.length}` : `暂不考虑 ${props.jobs.filter(job => job.review_status === "ignored").length}`}</button>)}</nav>
        <span>{props.learnedFeedbackCount ? `已参考 ${props.learnedFeedbackCount} 条本地反馈排序` : "点击“不合适”的原因会用于调整后续推荐"}</span>
      </div>

      <div className="recommendation-list">
        {visible.map(job => {
          const target = props.targetJobs.some(item => item.job_post_id === job.id);
          const recommendation = recommendationByJob.get(job.id);
          const reasons = recommendation?.reasons || recommendationReasons(job, direction);
          const conflicts = recommendation?.conflicts || conflictReasons(job, direction);
          const level = recommendation?.relevance_level || (conflicts.length ? "conflict" : reasons.length >= 2 ? "strong" : "possible");
          return <article className={`recommendation-card ${job.review_status === "ignored" ? "ignored" : ""}`} key={job.id}>
            <div className="recommendation-rank"><span className={level}>{levelName(level)}</span><small>{recommendation?.freshness.label || job.first_seen_at?.slice(0, 10) || "本地收录"}</small>{recommendation?.duplicate.possible && <em>可能重复</em>}</div>
            <div className="recommendation-main">
              <span className="eyebrow">{job.company_name_raw || "公司待确认"}</span><h2>{job.title}</h2><p className="job-meta">{[job.city, job.salary_text, job.experience, job.education].filter(Boolean).join(" · ") || "岗位条件待整理"}</p>
              <div className="reason-box"><strong>为什么推荐</strong>{reasons.length ? reasons.map(item => <span key={item}>✓ {item}</span>) : <span>岗位刚刚收录，建议打开原文判断。</span>}</div>
              {conflicts.length > 0 && <div className="conflict-box"><strong>需要确认</strong>{conflicts.map(item => <span key={item}>! {item}</span>)}</div>}
              {recommendation?.feedback_effects.length ? <div className="feedback-box"><strong>参考了你的选择</strong>{recommendation.feedback_effects.map(item => <span key={item}>↳ {item}</span>)}</div> : null}
              {recommendation?.duplicate.possible && <p className="duplicate-note">{recommendation.duplicate.reason}，已找到 {recommendation.duplicate.related_job_ids.length} 条相似记录。</p>}
              <div className="tags">{job.skills.slice(0, 8).map(skill => <span key={skill}>{skill}</span>)}</div>
            </div>
            <div className="recommendation-actions">
              <button disabled={target || working === job.id} onClick={() => run(job.id, () => props.onTarget(job.id))}>{working === job.id ? "正在建立岗位项目…" : target ? "已加入重点岗位" : "感兴趣，继续分析"}</button>
              {job.review_status === "ignored" ? <button className="secondary-button" onClick={() => props.onReview(job.id, "inbox")}>重新考虑</button> : <button className="secondary-button" onClick={() => setIgnoring(ignoring === job.id ? "" : job.id)}>不合适</button>}
              {job.source_url && <a href={job.source_url} target="_blank" rel="noreferrer">查看原岗位 ↗</a>}
              <button className="text-button" onClick={() => props.onVersions(job.id)}>查看来源变化</button>
            </div>
            {ignoring === job.id && <div className="ignore-reasons"><span>为什么不合适？</span>{ignoreReasons.map(reason => <button key={reason} onClick={() => run(`ignore-${job.id}`, async () => { await props.onReview(job.id, "ignored", reason); setIgnoring(""); })}>{reason}</button>)}<button onClick={() => setIgnoring("")}>取消</button></div>}
          </article>;
        })}
        {!visible.length && <div className="recommendation-empty"><strong>{mode === "inbox" ? "这一批已经判断完了" : "这里还没有岗位"}</strong><p>{direction ? "可以再运行一次今日搜索，系统会继续寻找新的岗位。" : "先设置一个求职方向。"}</p>{direction ? <button onClick={() => props.onStartDaily(direction.id)}>再找一批</button> : <button onClick={props.onDirections}>设置方向</button>}</div>}
      </div>

      <details className="advanced-operations">
        <summary>高级运行详情与手动工具</summary>
        <div className="advanced-grid">
          <section><span className="eyebrow">浏览器连接</span><h3>{props.pairing ? "配对码已生成" : "连接本地浏览器扩展"}</h3><p>仅在扩展未连接或需要重新配对时使用。</p><button className="secondary-button" onClick={props.onPair}>生成配对码</button>{props.pairing && <code>{props.pairing.token}</code>}</section>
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
