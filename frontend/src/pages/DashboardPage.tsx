import type { AppView } from "../components/AppShell";

type Props = {
  counts: { directions: number; candidates: number; targets: number; applications: number; waitingBrowser: number };
  directions: { id: string; name: string; roles: string[]; search_mode: string }[];
  activeDirectionId: string;
  actions: { id: string; kind: string; title: string; detail: string; action_label: string; action_view: string; priority: number; related_id?: string | null }[];
  runs: { id: string; status: string; summary: string; created_at: string }[];
  recentJobs: { id: string; title: string; company?: string | null; city?: string | null }[];
  busy: boolean;
  refreshedAt: number;
  onNavigate: (view: AppView) => void;
  onStart: (targetId: string) => void;
  onOpenAction: (item: Props["actions"][number]) => void;
  onRefresh: () => void;
};

export function DashboardPage(props: Props) {
  const primaryDirection = props.directions.find(item => item.id === props.activeDirectionId) || props.directions[0];
  const mustHandle = props.actions.filter(item => item.kind === "browser_action" || item.kind === "browser_ready" || item.kind === "automation_error");
  const latestRun = props.runs[0];
  const today = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", weekday: "long" }).format(new Date());

  return (
    <div className="today-page page-enter">
      <section className="today-command">
        <div className="today-date"><span>今天</span><strong>{today}</strong></div>
        <div className="today-thesis">
          <span className="eyebrow">求职值班台</span>
          <h1>{!primaryDirection ? "先定方向，剩下的交给系统" : mustHandle.length ? `有 ${mustHandle.length} 件事需要你确认` : "今天的岗位，我来替你找"}</h1>
          <p>{!primaryDirection ? "可以自己填写，也可以从简历生成候选方向。核心岗位词始终由你控制。" : latestRun?.summary || `将围绕“${primaryDirection.name}”自动生成搜索词、安排来源并汇总岗位。`}</p>
          {!primaryDirection
            ? <button onClick={() => props.onNavigate("directions")}>设置求职方向 →</button>
            : <button disabled={props.busy} onClick={() => props.onStart(primaryDirection.id)}>{props.busy ? "正在安排今天的搜索…" : "开始今天的搜索 →"}</button>}
          {primaryDirection && <button className="text-button command-secondary" onClick={() => props.onNavigate("directions")}>调整方向与关键词</button>}
        </div>
        <div className="today-pulse" aria-label="今日求职状态">
          <div><strong>{props.counts.candidates}</strong><span>待看岗位</span></div>
          <div><strong>{props.counts.targets}</strong><span>重点岗位</span></div>
          <div className={mustHandle.length ? "attention" : ""}><strong>{mustHandle.length}</strong><span>必须处理</span></div>
        </div>
      </section>

      <section className="today-queue">
        <header><div><span className="eyebrow">只把必须的事交给你</span><h2>今日行动</h2></div><div className="today-queue-status"><small>更新于 {new Date(props.refreshedAt).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</small>{props.actions.length > 0 && <span>{props.actions.length} 项</span>}<button className="text-button" onClick={props.onRefresh}>立即刷新</button></div></header>
        <div className="action-stack">
          {props.actions.map((item, index) => (
            <article key={item.id} className={item.kind === "browser_action" || item.kind === "browser_ready" || item.kind === "automation_error" ? "urgent" : ""}>
              <span className="action-index">{String(index + 1).padStart(2, "0")}</span>
              <div><strong>{item.title}</strong><p>{item.detail}</p></div>
              <button onClick={() => props.onOpenAction(item)}>{item.action_label}</button>
            </article>
          ))}
          {!props.actions.length && <div className="queue-clear"><span>✓</span><div><strong>暂时没有必须处理的事项</strong><p>你可以开始今天的搜索，或者去查看已经找到的岗位。</p></div><button className="secondary-button" onClick={() => props.onNavigate("search")}>查看岗位推荐</button></div>}
        </div>
      </section>

      <section className="today-lower">
        <div className="today-recommendations">
          <header><div><span className="eyebrow">最近发现</span><h2>先看这几份岗位</h2></div><button className="text-button" onClick={() => props.onNavigate("search")}>查看全部 →</button></header>
          {props.recentJobs.slice(0, 4).map(job => <article key={job.id}><div><strong>{job.title}</strong><p>{[job.company, job.city].filter(Boolean).join(" · ") || "岗位信息待整理"}</p></div><button className="secondary-button" onClick={() => props.onNavigate("search")}>去判断</button></article>)}
          {!props.recentJobs.length && <div className="plain-empty">完成第一次搜索后，值得看的岗位会出现在这里。</div>}
        </div>
        <aside className="direction-card">
          <span className="eyebrow">当前值守方向</span>
          {primaryDirection ? <><h2>{primaryDirection.name}</h2><div>{primaryDirection.roles.map(role => <mark key={role}>{role}</mark>)}</div><p>{primaryDirection.search_mode === "strict" ? "严格搜索" : primaryDirection.search_mode === "explore" ? "探索搜索" : "平衡搜索"} · 关键词由你控制</p><button className="secondary-button" onClick={() => props.onNavigate("directions")}>查看搜索边界</button></> : <><h2>尚未设置</h2><p>系统不会在没有得到你确认的情况下替你决定职业方向。</p></>}
        </aside>
      </section>
    </div>
  );
}
