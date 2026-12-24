import ApplicationLinks, { ApplicationLinkData, CheckLink, ConfirmLink } from "../components/ApplicationLinks";
import React, { useState } from "react";

type Resume = { id: string; name: string };
type PracticeItem = { id: string; source_type: string; prompt: string; answer_outline: string; user_answer: string; status: "todo" | "practicing" | "ready" };
type Debrief = { id: string; stage: string; outcome: string; difficulty?: number | null; questions: string[]; went_well: string[]; gaps: string[]; notes?: string | null; next_action?: string | null; created_at: string };
type TargetJob = {
  id: string;
  job_post_id: string;
  resume_id?: string | null;
  status: string;
  priority: number;
  notes?: string | null;
  job: ApplicationLinkData & { title: string; company_name_raw?: string | null; city?: string | null; salary_text?: string | null; skills?: string[]; source_url?: string | null };
  resume?: { id: string; name: string } | null;
  match_score?: number | null;
  interview_count: number;
  preparation_count: number;
  application_status?: string | null;
};

type Workspace = {
  target_job: TargetJob;
  latest_match?: {
    total_score: number;
    hard_gaps: string[];
    skill_gaps: string[];
    evidence_gaps: string[];
    matched_evidence: string[];
    interview_risks: string[];
    recommendations: string[];
  } | null;
  interview_intelligence: {
    evidence_count: number;
    sources: Record<string, number>;
    stages: [string, number][];
    topics: [string, number][];
    questions: { normalized_question: string; raw_question: string; topic?: string | null; stage?: string | null; sample_count: number }[];
    items: { evidence_item_id: string; title: string; source_url?: string | null; published_at?: string | null; relevance_tier: string; relevance_score: number; match_reasons: string[] }[];
    latest_search_run?: { status: string; queries: { query: string; status: string; found_count: number }[]; browser_task_ids: string[] } | null;
    coverage?: { score: number; level: string; tier_counts: Record<string, number>; gaps: string[]; stage_count: number; topic_count: number; question_count: number };
  };
  latest_preparation?: { confidence_score: number; focus_topics: string[]; risk_items: string[]; action_items: string[]; citations: { title: string; source_url?: string | null }[] } | null;
  application?: { status?: string } | null;
  next_action: { kind: string; title: string; view: string };
  readiness: { level: string; completed_steps: number; total_steps: number; checks: { id: string; label: string; done: boolean }[]; gaps: string[]; application_started: boolean };
  brief: { headline: string; fit_level: string; strengths: string[]; risks: string[]; focus_topics: string[]; sample_questions: string[]; source_count: number };
  practice_summary: { total: number; todo: number; practicing: number; ready: number; latest_debrief_at?: string | null };
};

type Props = {
  onCheck: CheckLink;
  onConfirm: ConfirmLink;
  targets: TargetJob[];
  resumes: Resume[];
  activeId: string;
  workspace: Workspace | null;
  tab: string;
  busy: string;
  onSelect: (id: string) => void;
  onTab: (tab: string) => void;
  onResume: (resumeId: string) => void;
  onStatus: (status: string) => void;
  onAnalyze: () => void;
  onSearchInterviews: () => void;
  onRefreshEvidence: () => void;
  onPrepare: () => void;
  practiceItems: PracticeItem[];
  debriefs: Debrief[];
  onGeneratePractice: () => void;
  onUpdatePractice: (id: string, payload: { user_answer?: string; status?: string }) => void;
  onSaveDebrief: (payload: Record<string, unknown>) => Promise<void>;
  onNavigateSearch: () => void;
  onNavigateProgress: () => void;
  browserTasks: { id: string; platform: string; status: string; captured_count: number; max_jobs: number; user_action_reason?: string | null; query?: Record<string, unknown> }[];
  onResumeBrowserTask: (id: string) => void;
  onNavigateLibrary: () => void;
};

const statusCopy: Record<string, string> = {
  considering: "正在考虑", preparing: "准备中", ready: "材料就绪", applied: "已投递",
  interviewing: "面试中", offer: "已获 Offer", rejected: "已结束", archived: "已归档",
};
const tierCopy: Record<string, string> = {
  exact: "同公司同岗位", close_role: "同公司相邻岗位", company: "同公司参考", role: "同岗位参考", general: "通用参考",
};
const tabs = [["overview", "总览"], ["match", "匹配分析"], ["interview", "面试情报"], ["preparation", "准备计划"], ["practice", "练习与复盘"], ["progress", "材料与进度"]];

export function TargetJobsPage(props: Props) {
  const [collectorOpen, setCollectorOpen] = useState(false);
  const [collectorStep, setCollectorStep] = useState(1);
  const [answerDrafts, setAnswerDrafts] = useState<Record<string, string>>({});
  const [debriefOpen, setDebriefOpen] = useState(false);
  const [debriefSaving, setDebriefSaving] = useState(false);
  const [debriefError, setDebriefError] = useState("");
  const [debrief, setDebrief] = useState({ stage: "一面", outcome: "pending", difficulty: "", questions: "", went_well: "", gaps: "", next_action: "", notes: "" });
  if (!props.targets.length) {
    return <section className="target-empty page-enter"><span className="eyebrow">目标岗位</span><h1>先选一个真正想争取的岗位</h1><p>加入目标后，简历匹配、面经搜集、准备计划和投递进度都会围绕它展开。</p><button onClick={props.onNavigateSearch}>去岗位档案选择</button></section>;
  }
  const target = props.workspace?.target_job || props.targets.find((item) => item.id === props.activeId) || props.targets[0];
  const intel = props.workspace?.interview_intelligence;
  const match = props.workspace?.latest_match;
  const prep = props.workspace?.latest_preparation;
  const interviewTasks = props.browserTasks.filter((task) => task.platform === "nowcoder" && task.query?.target_job_id === target.id);
  const coverage = intel?.coverage;
  return <div className="target-workspace page-enter">
    <aside className="target-rail" aria-label="目标岗位列表">
      <div className="target-rail-heading"><span>目标岗位</span><strong>{props.targets.length}</strong></div>
      {props.targets.map((item) => <button key={item.id} className={item.id === target.id ? "active" : ""} onClick={() => props.onSelect(item.id)}>
        <span>{item.job.company_name_raw || "公司待确认"}</span><strong>{item.job.title}</strong><small>{statusCopy[item.status] || item.status} · {item.match_score == null ? "待匹配" : fitLabel(item.match_score)}</small>
      </button>)}
    </aside>

    <section className="dossier">
      <header className="dossier-header">
        <div><span className="eyebrow">{target.job.company_name_raw || "目标公司"}</span><h1>{target.job.title}</h1><p>{[target.job.city, target.job.salary_text, statusCopy[target.status]].filter(Boolean).join(" · ")}</p></div>
        <div className="dossier-controls">
          <label>使用简历<select value={target.resume_id || ""} onChange={(event: any) => props.onResume(event.target.value)}><option value="">选择简历</option>{props.resumes.map((resume) => <option value={resume.id} key={resume.id}>{resume.name}</option>)}</select></label>
          <label>岗位状态<select value={target.status} onChange={(event: any) => props.onStatus(event.target.value)}>{Object.entries(statusCopy).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
          <ApplicationLinks job={target.job} onConfirm={props.onConfirm} onCheck={props.onCheck} />
        </div>
      </header>

      <nav className="dossier-tabs" aria-label="岗位档案内容">{tabs.map(([id, label]) => <button key={id} className={props.tab === id ? "active" : ""} onClick={() => props.onTab(id)}>{label}</button>)}</nav>

      {!props.workspace ? <div className="dossier-loading">正在整理岗位档案……</div> : <>
        {props.tab === "overview" && <div className="dossier-overview">
          <div className="next-action"><span className="eyebrow">下一步</span><h2>{props.workspace.next_action.title}</h2><button onClick={() => props.onTab(props.workspace!.next_action.view)}>现在处理 →</button></div>
          <section className="readiness-ticket">
            <div className="readiness-copy"><span className="eyebrow">投递前准备度</span><h2>{props.workspace.readiness.level}</h2><p>已完成 {props.workspace.readiness.completed_steps}/{props.workspace.readiness.total_steps} 个必要检查。这里不是综合评分，只告诉你还缺什么。</p></div>
            <div className="readiness-checks">{props.workspace.readiness.checks.map(item => <span className={item.done ? "done" : ""} key={item.id}>{item.done ? "✓" : "○"} {item.label}</span>)}</div>
            <div className="readiness-gaps"><strong>{props.workspace.readiness.gaps.length ? "投递前还要确认" : "必要信息已经齐备"}</strong>{props.workspace.readiness.gaps.map(item => <p key={item}>— {item}</p>)}</div>
          </section>
          <div className="dossier-spine" aria-label="岗位推进状态">
            <StatusNode done title="岗位已归档" note={target.job.company_name_raw || "公司待确认"} />
            <StatusNode done={Boolean(target.resume_id)} title="已选择简历" note={target.resume?.name || "等待选择"} />
            <StatusNode done={Boolean(match)} title="匹配分析" note={match ? fitLabel(match.total_score) : "尚未分析"} />
            <StatusNode done={Boolean(intel?.evidence_count)} title="面试情报" note={intel?.evidence_count ? `${intel.evidence_count} 条证据` : "等待搜集"} />
            <StatusNode done={Boolean(prep)} title="准备计划" note={prep ? `${prep.action_items.length} 项行动` : "尚未生成"} />
            <StatusNode done={Boolean(target.application_status)} title="投递与面试" note={target.application_status || "尚未投递"} />
          </div>
          <section className="campaign-brief"><header><div><span className="eyebrow">岗位作战摘要</span><h2>{props.workspace.brief.fit_level}</h2></div><small>{props.workspace.brief.source_count} 条面经证据</small></header><div className="campaign-brief-grid"><BriefColumn title="当前优势" items={props.workspace.brief.strengths} empty="等待匹配分析" /><BriefColumn title="主要风险" items={props.workspace.brief.risks} empty="暂未发现明确风险" /><BriefColumn title="优先准备" items={props.workspace.brief.focus_topics} empty="等待生成准备清单" /><BriefColumn title="可以先练的问题" items={props.workspace.brief.sample_questions} empty="等待面经问题样本" /></div></section>
        </div>}

        {props.tab === "match" && <div className="dossier-section"><SectionLead eyebrow="简历 × JD" title="这份简历为什么适合，哪里可能被追问" action="重新分析" busy={props.busy === "match"} disabled={!target.resume_id} onAction={props.onAnalyze} />{match ? <div className="report-grid"><Report title="匹配证据" items={match.matched_evidence} /><Report title="硬条件缺口" items={match.hard_gaps} /><Report title="技能缺口" items={match.skill_gaps} /><Report title="证据不足" items={match.evidence_gaps} /><Report title="面试风险" items={match.interview_risks} /><Report title="建议动作" items={match.recommendations} /></div> : <Empty title="还没有匹配分析" body="选择简历后，系统会把真实匹配、能力缺口和可能追问分开说明。" />}</div>}

        {props.tab === "interview" && <div className="dossier-section"><SectionLead eyebrow="跨平台证据" title="这家公司这个岗位，可能怎么考" action="开始搜集面经" busy={props.busy === "interview"} onAction={() => { setCollectorOpen(true); setCollectorStep(1); }} secondary="关联已有资料" onSecondary={props.onRefreshEvidence} />
          {collectorOpen && <div className="interview-collector">
            <nav>{["确认范围", "准备来源", "执行任务"].map((label, index) => <button key={label} className={collectorStep === index + 1 ? "active" : collectorStep > index + 1 ? "done" : ""} onClick={() => setCollectorStep(index + 1)}><span>{collectorStep > index + 1 ? "✓" : index + 1}</span>{label}</button>)}</nav>
            {collectorStep === 1 && <div className="collector-body"><span className="eyebrow">搜索对象</span><h3>{target.job.company_name_raw || "公司待确认"} · {target.job.title}</h3><p>系统会先搜索同公司同岗位，再补充一面、二面、笔试和相邻岗位，不会把所有结果都当成确定事实。</p><div className="query-preview">{previewQueries(target.job.company_name_raw || "目标公司", target.job.title).map(item => <code key={item}>{item}</code>)}</div><div className="collector-actions"><button className="secondary-button" onClick={() => setCollectorOpen(false)}>取消</button><button onClick={() => setCollectorStep(2)}>确认范围 →</button></div></div>}
            {collectorStep === 2 && <div className="collector-body"><span className="eyebrow">本轮来源</span><div className="collector-sources"><article className="active"><span>✓ 已选择</span><h3>牛客</h3><p>需要已安装扩展并登录牛客。搜索确认、验证码和风控由你处理。</p></article><article className="active"><span>✓ 自动执行</span><h3>本地已有资料</h3><p>同时重新检查资料库中已导入的面经，符合相关性条件的会自动关联。</p></article><button onClick={props.onNavigateLibrary}><span>手动补充</span><h3>链接、文本或截图</h3><p>对不适合自动采集的平台，可以打开页面后保存到本地资料库。</p></button></div><div className="collector-actions"><button className="secondary-button" onClick={() => setCollectorStep(1)}>← 返回</button><button onClick={() => setCollectorStep(3)}>检查执行步骤 →</button></div></div>}
            {collectorStep === 3 && <div className="collector-body"><span className="eyebrow">执行前检查</span><ol className="preflight-list"><li><span>1</span><div><strong>确认浏览器扩展已连接</strong><p>首次连接入口在“岗位推荐”；验证一次后会长期保存在扩展本地，不需要每次填写口令。</p></div></li><li><span>2</span><div><strong>打开并登录牛客</strong><p>保持牛客标签页打开，然后点击下面的创建任务按钮。</p></div></li><li><span>3</span><div><strong>按提示确认搜索</strong><p>扩展填写搜索词后会暂停；完成搜索后在这里恢复任务。</p></div></li></ol><div className="collector-actions"><button className="secondary-button" onClick={() => setCollectorStep(2)}>← 返回</button><button disabled={props.busy === "interview"} onClick={() => { props.onRefreshEvidence(); props.onSearchInterviews(); }}>{props.busy === "interview" ? "正在创建…" : "创建搜集任务"}</button></div></div>}
          </div>}
          {intel?.latest_search_run && <div className="search-run"><strong>最近搜集任务 · {intel.latest_search_run.status}</strong><p>{intel.latest_search_run.queries.map((item) => `${item.query}（${item.status}）`).join("　")}</p>{intel.latest_search_run.browser_task_ids.length > 0 && <small>已创建 {intel.latest_search_run.browser_task_ids.length} 个本地浏览器任务，请打开牛客并在扩展中执行。</small>}</div>}
          {interviewTasks.map(task => <article className="browser-action interview-browser-action" key={task.id}><div><strong>牛客 · {browserStatus(task.status)}</strong><p>已保存 {task.captured_count}/{task.max_jobs} 条可见内容</p>{task.user_action_reason && <small>下一步：{browserReason(task.user_action_reason)}</small>}</div>{task.status === "waiting_user" && <button onClick={() => props.onResumeBrowserTask(task.id)}>我已处理，继续</button>}</article>)}
          {coverage && <div className="coverage-report"><div className="coverage-score"><span>情报覆盖</span><strong>{coverage.score}</strong><small>{coverage.level}</small></div><div className="coverage-detail"><div><span>同岗样本</span><strong>{coverage.tier_counts.exact || 0}</strong></div><div><span>面试阶段</span><strong>{coverage.stage_count}</strong></div><div><span>问题样本</span><strong>{coverage.question_count}</strong></div></div><div className="coverage-gaps"><strong>{coverage.gaps.length ? "还缺什么" : "覆盖已具备可用基础"}</strong>{coverage.gaps.map(item => <p key={item}>— {item}</p>)}</div></div>}
          {intel?.evidence_count ? <><div className="intel-columns"><div><h3>可能流程</h3><div className="stage-flow">{intel.stages.map(([stage, count]) => <span key={stage}>{stage}<small>{count} 条</small></span>)}</div></div><div><h3>高频考点</h3><div className="tags">{intel.topics.map(([topic, count]) => <span key={topic}>{topic} · {count}</span>)}</div></div></div>
          <div className="question-ledger"><h3>问题样本</h3>{intel.questions.length ? intel.questions.map((question, index) => <article key={question.normalized_question}><span>{String(index + 1).padStart(2, "0")}</span><div><strong>{question.raw_question}</strong><small>{[question.stage, question.topic, `${question.sample_count} 篇提到`].filter(Boolean).join(" · ")}</small></div></article>) : <p className="muted">已找到面经，但尚未抽取到明确的问题句。</p>}</div>
          <div className="evidence-ledger"><h3>原始面经</h3>{intel.items.map((item) => <article key={item.evidence_item_id}><div><strong>{item.title}</strong><small>{tierCopy[item.relevance_tier] || item.relevance_tier} · 相关度 {Math.round(item.relevance_score * 100)}% · {item.match_reasons.join("、")}</small></div>{item.source_url && <a href={item.source_url} target="_blank" rel="noreferrer">原文 ↗</a>}</article>)}</div></> : <Empty title="还没有这个岗位的面经证据" body="系统会用公司、岗位别名和面试阶段生成搜索词。需要登录时，浏览器扩展会在牛客页面等待你确认。" />}
        </div>}

        {props.tab === "preparation" && <div className="dossier-section"><SectionLead eyebrow="匹配缺口 × 面经高频" title="只准备这个岗位最值得准备的内容" action="生成准备计划" busy={props.busy === "preparation"} disabled={!target.resume_id} onAction={props.onPrepare} />{prep ? <div className="preparation-layout"><Report title="准备重点" items={prep.focus_topics} /><Report title="主要风险" items={prep.risk_items} /><Report title="行动清单" items={prep.action_items} />{prep.citations.length > 0 && <div className="report-card"><h3>依据</h3>{prep.citations.map((item) => <p key={item.title}>{item.source_url ? <a href={item.source_url} target="_blank" rel="noreferrer">{item.title} ↗</a> : item.title}</p>)}</div>}</div> : <Empty title="还没有岗位准备计划" body="先完成匹配并搜集一些面经，计划会同时考虑 JD 重要度、简历薄弱项和真实问题样本。" />}</div>}

        {props.tab === "practice" && <div className="dossier-section practice-desk">
          <SectionLead eyebrow="面经问题 × 匹配风险" title="练到能用自己的经历讲清楚" action="整理练习题" busy={props.busy === "practice"} onAction={props.onGeneratePractice} />
          <div className="practice-meter"><div><strong>{props.workspace.practice_summary.ready}/{props.workspace.practice_summary.total}</strong><span>已掌握</span></div><p>回答草稿只保存在本地。提示词会要求使用可核对经历，不会替你编造项目。</p><button className="secondary-button" onClick={() => setDebriefOpen(!debriefOpen)}>＋ 面试后复盘</button></div>
          {debriefOpen && <form className="debrief-sheet" onSubmit={async event => { event.preventDefault(); setDebriefSaving(true); setDebriefError(""); try { await props.onSaveDebrief({
            stage: debrief.stage, outcome: debrief.outcome, difficulty: debrief.difficulty ? Number(debrief.difficulty) : null,
            questions: splitLines(debrief.questions), went_well: splitLines(debrief.went_well), gaps: splitLines(debrief.gaps),
            next_action: debrief.next_action || null, notes: debrief.notes || null,
          }); setDebriefOpen(false); setDebrief({ stage: "一面", outcome: "pending", difficulty: "", questions: "", went_well: "", gaps: "", next_action: "", notes: "" }); } catch { setDebriefError("保存失败，内容仍保留在这里。请检查本地后端后重试。"); } finally { setDebriefSaving(false); } }}>
            <header><div><span className="eyebrow">两分钟复盘</span><h3>趁记忆还新鲜，留下真实问题</h3></div><button type="button" className="text-button" onClick={() => setDebriefOpen(false)}>关闭</button></header>
            <div className="debrief-grid"><label>阶段<input value={debrief.stage} onChange={event => setDebrief({ ...debrief, stage: event.target.value })} placeholder="一面 / 二面 / 笔试" /></label><label>结果<select value={debrief.outcome} onChange={event => setDebrief({ ...debrief, outcome: event.target.value })}><option value="pending">等待结果</option><option value="passed">通过</option><option value="rejected">未通过</option><option value="unknown">未知</option></select></label><label>难度 1–5<input type="number" min="1" max="5" value={debrief.difficulty} onChange={event => setDebrief({ ...debrief, difficulty: event.target.value })} /></label></div>
            <label>实际问了什么<textarea value={debrief.questions} onChange={event => setDebrief({ ...debrief, questions: event.target.value })} placeholder="每行一个问题；保存后自动进入练习题" /></label>
            <div className="debrief-halves"><label>讲得比较好的地方<textarea value={debrief.went_well} onChange={event => setDebrief({ ...debrief, went_well: event.target.value })} /></label><label>卡住或需要补齐<textarea value={debrief.gaps} onChange={event => setDebrief({ ...debrief, gaps: event.target.value })} /></label></div>
            <label>下一步<input value={debrief.next_action} onChange={event => setDebrief({ ...debrief, next_action: event.target.value })} placeholder="例如：周五前补一版项目取舍回答" /></label>
            <label>补充笔记<textarea value={debrief.notes} onChange={event => setDebrief({ ...debrief, notes: event.target.value })} /></label>
            {debriefError && <p className="inline-save-error">{debriefError}</p>}
            <footer><small>复盘会作为这个岗位的私有本地证据保存。</small><button disabled={debriefSaving}>{debriefSaving ? "保存中…" : "保存并回到练习"}</button></footer>
          </form>}
          {props.practiceItems.length ? <div className="practice-stack">{props.practiceItems.map((item, index) => <article className={`practice-card ${item.status}`} key={item.id}>
            <header><span>{String(index + 1).padStart(2, "0")}</span><div><small>{practiceSource(item.source_type)}</small><h3>{item.prompt}</h3></div><strong>{practiceStatus(item.status)}</strong></header>
            <div className="answer-outline"><span>回答骨架</span><p>{item.answer_outline}</p></div>
            <label>我的回答<textarea value={answerDrafts[item.id] ?? item.user_answer} onChange={event => setAnswerDrafts({ ...answerDrafts, [item.id]: event.target.value })} onBlur={() => { const value = answerDrafts[item.id]; if (value !== undefined && value !== item.user_answer) props.onUpdatePractice(item.id, { user_answer: value }); }} placeholder="先写关键词也可以，离开输入框后自动保存。" /></label>
            <footer><span>练习状态</span><div>{(["todo", "practicing", "ready"] as const).map(status => <button className={item.status === status ? "active" : ""} key={status} onClick={() => props.onUpdatePractice(item.id, { status })}>{practiceStatus(status)}</button>)}</div></footer>
          </article>)}</div> : <Empty title="还没有练习题" body="点击“整理练习题”，系统会从真实面经问题、匹配风险和准备重点中挑出第一组题。" />}
          {props.debriefs.length > 0 && <section className="debrief-timeline"><h3>面试复盘</h3>{props.debriefs.map(item => <article key={item.id}><div><strong>{item.stage} · {debriefOutcome(item.outcome)}</strong><small>{new Date(item.created_at).toLocaleString()} {item.difficulty ? `· 难度 ${item.difficulty}/5` : ""}</small></div><p>{item.questions.length ? `实际问题：${item.questions.join("；")}` : item.notes || "已完成复盘"}</p>{item.next_action && <span>下一步：{item.next_action}</span>}</article>)}</section>}
        </div>}

        {props.tab === "progress" && <div className="dossier-section"><SectionLead eyebrow="材料与进度" title="从准备完成到拿到结果" action="打开求职进度" onAction={props.onNavigateProgress} /><div className="progress-bridge"><span className={props.workspace.application ? "done" : ""}>{props.workspace.application ? "已有投递记录" : "尚未创建投递"}</span><h3>{props.workspace.application?.status ? `当前状态：${props.workspace.application.status}` : "准备好后，再进入投递动作"}</h3><p>定向简历、材料生成、浏览器投递辅助和面试时间线仍在独立的求职进度页管理；这里保留岗位上下文和当前状态。</p></div></div>}
      </>}
    </section>
  </div>;
}

function StatusNode({ done, title, note }: { done: boolean; title: string; note: string }) { return <div className={done ? "done" : ""}><span>{done ? "✓" : ""}</span><div><strong>{title}</strong><small>{note}</small></div></div>; }
function SummaryCard({ label, value, note }: { label: string; value: string; note: string }) { return <article><span>{label}</span><strong>{value}</strong><small>{note}</small></article>; }
function SectionLead({ eyebrow, title, action, secondary, busy, disabled, onAction, onSecondary }: { eyebrow: string; title: string; action?: string; secondary?: string; busy?: boolean; disabled?: boolean; onAction?: () => void; onSecondary?: () => void }) { return <header className="section-lead"><div><span className="eyebrow">{eyebrow}</span><h2>{title}</h2></div><div>{secondary && <button className="secondary-button" onClick={onSecondary}>{secondary}</button>}{action && <button disabled={disabled || busy} onClick={onAction}>{busy ? "处理中…" : action}</button>}</div></header>; }
function Report({ title, items }: { title: string; items: string[] }) { return <div className="report-card"><h3>{title}</h3>{items.length ? <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul> : <p className="muted">暂无明显问题</p>}</div>; }
function Empty({ title, body }: { title: string; body: string }) { return <div className="dossier-empty"><strong>{title}</strong><p>{body}</p></div>; }
function BriefColumn({ title, items, empty }: { title: string; items: string[]; empty: string }) { return <div><h3>{title}</h3>{items.length ? items.map(item => <p key={item}>— {item}</p>) : <p className="muted">{empty}</p>}</div>; }
function fitLabel(score: number) { return score >= 75 ? "初步匹配较高" : score >= 45 ? "初步匹配一般" : "需要谨慎判断"; }
function previewQueries(company: string, role: string) { const cleanRole = role.startsWith(company) ? role.slice(company.length).trim() : role; const shortRole = cleanRole.replace(/[（(].*?[)）]/g, "").replace(/(高级|资深|初级|工程师|专家|顾问)$/g, "").trim(); return [`${company} ${cleanRole} 面经`, `${company} ${cleanRole} 笔试`, `${company} ${shortRole} 一面 二面`]; }
function browserStatus(status: string) { return ({ ready: "等待扩展执行", claimed: "扩展已接手", running: "正在采集", waiting_user: "需要你操作", completed: "已完成", failed: "执行失败" } as Record<string, string>)[status] || status; }
function browserReason(reason: string) { return ({ login_required: "请先登录牛客", captcha_required: "请完成页面验证码", risk_control: "请完成安全验证", condition_confirmation: "请确认并执行搜索", layout_changed: "请确认当前页面是否仍为搜索或详情页" } as Record<string, string>)[reason] || reason; }
function splitLines(value: string) { return value.split(/\n|；/).map(item => item.trim()).filter(Boolean); }
function practiceSource(source: string) { return ({ interview_question: "真实面经", match_risk: "匹配风险", focus_topic: "准备重点", debrief: "本次面试", user: "手动添加" } as Record<string, string>)[source] || source; }
function practiceStatus(status: string) { return ({ todo: "未准备", practicing: "练习中", ready: "已掌握" } as Record<string, string>)[status] || status; }
function debriefOutcome(outcome: string) { return ({ pending: "等待结果", passed: "通过", rejected: "未通过", unknown: "未知" } as Record<string, string>)[outcome] || outcome; }
