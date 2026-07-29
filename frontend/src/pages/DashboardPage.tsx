import type { AppView } from "../components/AppShell";

type DashboardProps = {
  counts: { targets: number; jobs: number; resumes: number; applications: number; evidence: number; waitingBrowser: number };
  recentJobs: { id: string; title: string; company?: string | null; city?: string | null; status: string }[];
  onNavigate: (view: AppView) => void;
};

export function DashboardPage({ counts, recentJobs, onNavigate }: DashboardProps) {
  const next = !counts.targets
    ? { view: "search" as const, eyebrow: "从这里开始", title: "先写下你想找什么", body: "岗位方向、城市和不想看到的关键词，会成为之后所有搜索计划的边界。", action: "设置求职目标" }
    : !counts.jobs
      ? { view: "search" as const, eyebrow: "下一步", title: "让第一批岗位进入档案", body: "从公司官网、公开搜索或已登录的招聘平台采集，不需要先手工整理链接。", action: "开始找岗位" }
      : !counts.resumes
        ? { view: "resume" as const, eyebrow: "岗位已就绪", title: "导入简历，开始做真实匹配", body: "系统会把确认事实、待确认内容和禁止编造的能力分开处理。", action: "整理我的简历" }
        : !counts.applications
          ? { view: "resume" as const, eyebrow: "可以做选择了", title: "比较岗位与简历的差距", body: "选一个岗位生成差距报告，再决定准备、收藏还是投递。", action: "查看匹配分析" }
          : { view: "apply" as const, eyebrow: "继续推进", title: "检查投递与下一次行动", body: "把截止时间、笔试、面试和跟进事项留在同一条时间线上。", action: "查看投递进度" };

  return (
    <div className="dashboard-page page-enter">
      <section className="dashboard-thesis">
        <div>
          <span className="eyebrow">今日行动</span>
          <h1>{next.title}</h1>
          <p>{next.body}</p>
          <button onClick={() => onNavigate(next.view)}>{next.action}<span aria-hidden="true">→</span></button>
        </div>
        <div className="archive-index" aria-label="本地档案概览">
          <span>本地档案索引</span>
          <dl>
            <div><dt>岗位</dt><dd>{counts.jobs}</dd></div>
            <div><dt>证据</dt><dd>{counts.evidence}</dd></div>
            <div><dt>投递</dt><dd>{counts.applications}</dd></div>
          </dl>
          {counts.waitingBrowser > 0 && <p>{counts.waitingBrowser} 个浏览器任务等你处理</p>}
        </div>
      </section>

      <section className="process-ledger" aria-label="求职流程进度">
        {[
          ["目标", counts.targets > 0, counts.targets ? `${counts.targets} 份目标` : "尚未设置"],
          ["岗位", counts.jobs > 0, counts.jobs ? `${counts.jobs} 个已归档` : "等待采集"],
          ["简历", counts.resumes > 0, counts.resumes ? `${counts.resumes} 个版本` : "等待导入"],
          ["投递", counts.applications > 0, counts.applications ? `${counts.applications} 条记录` : "尚未开始"],
        ].map(([label, done, note], index) => (
          <div className={done ? "done" : ""} key={String(label)}>
            <span>{String(index + 1).padStart(2, "0")}</span><strong>{label}</strong><small>{note}</small>
          </div>
        ))}
      </section>

      <section className="dashboard-lower">
        <div className="recent-ledger">
          <div className="section-heading"><div><span className="eyebrow">最近入档</span><h2>岗位记录</h2></div><button className="text-button" onClick={() => onNavigate("search")}>查看全部</button></div>
          {recentJobs.length ? recentJobs.map((job) => (
            <article key={job.id}><div><h3>{job.title}</h3><p>{[job.company, job.city].filter(Boolean).join(" · ") || "公司信息待补全"}</p></div><span>{job.status}</span></article>
          )) : <div className="empty-invitation"><strong>还没有岗位记录</strong><p>执行搜索计划后，新的岗位会按时间出现在这里。</p></div>}
        </div>
        <aside className="principles-note">
          <span className="eyebrow">系统原则</span>
          <blockquote>没有来源的结论，不进入你的求职档案。</blockquote>
          <p>每个岗位、面经和建议都保留原始链接、本地快照和可信度。</p>
        </aside>
      </section>
    </div>
  );
}
