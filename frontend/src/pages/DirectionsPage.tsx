import React, { useEffect, useState } from "react";

type Direction = {
  id: string; name: string; company_preferences: string[]; roles: string[]; cities: string[]; role_aliases: string[];
  locked_keywords: string[]; suggested_keywords: string[]; exclude_keywords: string[];
  search_mode: "strict" | "balanced" | "explore"; enabled: boolean;
};

type Suggestion = {
  value: string; kind: "role" | "keyword"; source: "resume" | "market" | "existing_target";
  reason: string; confidence: number;
};
type SearchIntent = {
  summary: string; roles: string[]; cities: string[]; company_sizes: string[];
  experience?: string | null; experiences: string[]; candidate_type?: string | null; candidate_types: string[]; job_type?: string | null;
  industries: string[]; include_keywords: string[]; exclude_keywords: string[]; ai_enhanced: boolean;
};

type Props = {
  directions: Direction[];
  resumes: { id: string; name: string; updated_at: string; facts: { status: string }[] }[];
  activeId: string;
  selectedResumeId: string;
  draft: Record<string, string>;
  suggestions: Suggestion[];
  intent: SearchIntent | null;
  preview: { platform_queries: string[]; public_queries: string[]; queries: string[]; exclude_keywords: string[]; search_mode: string } | null;
  automation: { enabled: boolean; run_time_local: string; include_public_search: boolean; include_platform_search: boolean; last_run_at?: string | null; next_run_at?: string | null; last_status?: string | null; last_error?: string | null; updated_at?: string } | null;
  busy: string;
  onSelect: (id: string) => void;
  onNew: () => void;
  onResume: (id: string) => void;
  onDraft: (field: string, value: string) => void;
  onAnalyzeIntent: () => void;
  onSuggest: () => Promise<number>;
  onAccept: (item: Suggestion) => void;
  onDismiss: (item: Suggestion) => void;
  onSave: () => void;
  onStart: () => void;
  onSaveAutomation: (payload: { enabled: boolean; run_time_local: string; include_public_search: boolean; include_platform_search: boolean }) => void;
  onRequestNotifications: () => void;
  onNavigateResume: () => void;
};

const modeCopy = {
  strict: ["严格搜索", "只使用你确认的核心岗位词。"],
  balanced: ["平衡搜索", "使用核心岗位词和你接受的岗位别名。"],
  explore: ["探索搜索", "额外尝试系统建议的相邻岗位和技能词。"],
} as const;
const experienceOptions = ["经验不限", "在校生", "应届生", "1年以内", "1-3年", "3-5年", "5-10年", "10年以上"];
const candidateTypeOptions = ["社招", "校招", "实习"];
const jobTypeOptions = ["", "全职", "兼职", "实习"];

export function DirectionsPage(props: Props) {
  const [duty, setDuty] = useState({ enabled: false, run_time_local: "09:00", include_public_search: true, include_platform_search: true });
  const [suggestionNotice, setSuggestionNotice] = useState("");
  useEffect(() => {
    setDuty(props.automation ? {
      enabled: props.automation.enabled, run_time_local: props.automation.run_time_local,
      include_public_search: props.automation.include_public_search,
      include_platform_search: props.automation.include_platform_search,
    } : { enabled: false, run_time_local: "09:00", include_public_search: true, include_platform_search: true });
  }, [props.activeId, props.automation?.updated_at]);
  const csv = (value: string) => value.split(/[,，\n]/).map(item => item.trim()).filter(Boolean);
  const toggleMulti = (field: "experience" | "candidateType", value: string) => {
    const current = csv(props.draft[field] || "");
    let next = current.includes(value) ? current.filter(item => item !== value) : [...current, value];
    if (field === "experience") {
      next = value === "经验不限" && !current.includes(value) ? [value] : next.filter(item => item !== "经验不限");
    }
    props.onDraft(field, next.join(", "));
  };
  const sourceCopy = { resume: "来自简历", market: "来自岗位市场", existing_target: "已有方向" };
  const resumeLabel = (item: Props["resumes"][number]) => `${item.name} · 已确认 ${item.facts.filter(fact => fact.status === "confirmed").length} 项 · ${new Date(item.updated_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}`;
  const requestSuggestions = async () => {
    setSuggestionNotice("正在读取简历画像并生成候选方向…");
    try {
      const count = await props.onSuggest();
      setSuggestionNotice(count > 0 ? `已生成 ${count} 条候选建议，下面可以逐项加入或忽略。` : "没有新的建议：这份简历能识别出的方向可能已经加入当前设置，你仍可以直接修改核心岗位词。");
      if (count > 0) window.setTimeout(() => document.getElementById("direction-suggestions")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    } catch (error) {
      setSuggestionNotice(`生成失败：${error instanceof Error ? error.message : String(error)}`);
    }
  };

  return (
    <div className="directions-page page-enter">
      <header className="direction-hero">
        <div>
          <span className="eyebrow">你决定方向，系统负责找</span>
          <h1>想去什么样的公司，做什么工作？</h1>
          <p>先告诉 AI 目标公司类型（例如互联网大厂、互联网中厂、AI 创业公司）和岗位方向。核心岗位词不会被系统擅自修改。</p>
        </div>
        <div className="direction-hero-actions">
          <button className="secondary-button" onClick={props.onNew}>新增方向</button>
          <button onClick={props.onStart} disabled={!props.activeId || props.busy === "run"}>{props.busy === "run" ? "正在安排…" : "开始找岗"}</button>
        </div>
      </header>

      <section className="direction-onboarding">
        <div><span>1</span><p><strong>选择分析过的简历</strong>{props.resumes.length ? "系统只会基于这份简历提出候选方向，不会替你保存。" : "还没有简历。先导入并检查识别结果，再回来确认方向。"}</p></div>
        <div><span>2</span><p><strong>生成候选方向</strong>岗位名称和扩展关键词会标明来自简历还是本地岗位市场。</p></div>
        <div><span>3</span><p><strong>你来确认和修改</strong>至少确认一个核心岗位词，才能保存并开始找岗。</p></div>
        <aside>
          {props.resumes.length ? <><select value={props.selectedResumeId} onChange={event => { props.onResume(event.target.value); setSuggestionNotice(""); }}><option value="">选择简历</option>{props.resumes.map(item => <option key={item.id} value={item.id}>{resumeLabel(item)}</option>)}</select><button onClick={() => requestSuggestions()} disabled={!props.selectedResumeId || props.busy === "suggest"}>{props.busy === "suggest" ? "正在分析…" : "从简历生成建议"}</button>{suggestionNotice && <p className="direction-suggestion-notice" role="status">{suggestionNotice}</p>}</> : <button onClick={props.onNavigateResume}>先导入并分析简历 →</button>}
        </aside>
      </section>

      <div className="direction-layout">
        <aside className="direction-list">
          <span className="list-label">我的方向</span>
          {props.directions.map(item => (
            <button key={item.id} className={props.activeId === item.id ? "active" : ""} onClick={() => props.onSelect(item.id)}>
              <strong>{item.name}</strong>
              <small>{item.roles.join(" · ")}</small>
              <span>{item.enabled ? "方向已启用" : "方向已暂停"}</span>
            </button>
          ))}
          {!props.directions.length && <div className="direction-empty"><strong>还没有求职方向</strong><p>可以先导入简历，让系统给出候选方向，也可以直接填写。</p></div>}
        </aside>

        <main className="direction-editor">
          <section className="direction-block intent-translator">
            <div className="direction-block-head"><div><span>先说人话，再检查条件</span><h2>描述你想找的工作</h2></div><span className="control-seal">结果可修改</span></div>
            <div className="intent-input-row"><label>你想去什么样的公司？希望做什么岗位？<textarea value={props.draft.preferenceText || ""} onChange={event => props.onDraft("preferenceText", event.target.value)} placeholder="例如：想去上海或杭州的互联网中厂，做 1-3 年经验的 Java 后端全职岗位；不考虑外包。" /></label><button onClick={props.onAnalyzeIntent} disabled={!props.draft.preferenceText?.trim() || props.busy === "intent"}>{props.busy === "intent" ? "正在整理…" : "整理成筛选条件"}</button></div>
            {props.intent && <div className="intent-receipt"><header><span>{props.intent.ai_enhanced ? "AI 已整理" : "本地规则已整理"}</span><p>{props.intent.summary}</p></header><div>{[
              ["岗位", props.intent.roles], ["地点", props.intent.cities], ["经验", props.intent.experiences?.length ? props.intent.experiences : props.intent.experience ? [props.intent.experience] : []],
              ["求职类型", [...(props.intent.candidate_types?.length ? props.intent.candidate_types : props.intent.candidate_type ? [props.intent.candidate_type] : []), ...(props.intent.job_type ? [props.intent.job_type] : [])]], ["公司规模", props.intent.company_sizes],
            ].map(([label, values]) => <section key={String(label)}><small>{label}</small><strong>{(values as string[]).join(" · ") || "未限定"}</strong></section>)}</div><footer>以上内容已填入下方表单；最终以你保存时看到的字段为准。</footer></div>}
          </section>

          <section className="direction-block core-direction-block">
            <div className="direction-block-head"><div><span>由你锁定</span><h2>核心方向</h2></div><span className="control-seal">用户控制</span></div>
            <div className="direction-fields">
              <label>方向名称<input value={props.draft.name || ""} onChange={event => props.onDraft("name", event.target.value)} placeholder="例如：上海 Java 后端" /></label>
              <label>核心岗位词<input value={props.draft.roles || ""} onChange={event => props.onDraft("roles", event.target.value)} placeholder="Java 后端，后端开发工程师" /><small>这是搜索边界，至少填写一个。用逗号分隔。</small></label>
              <label>城市<input value={props.draft.cities || ""} onChange={event => props.onDraft("cities", event.target.value)} placeholder="上海，杭州" /></label>
              <label className="company-preference-field">目标公司偏好<textarea value={props.draft.companyPreferences || ""} onChange={event => props.onDraft("companyPreferences", event.target.value)} placeholder="互联网大厂，互联网中厂，成长期 AI 公司，字节跳动，小红书，不考虑外包公司" /><small>公司类型和具体公司都可以填。生成公司池时会优先读取这里，不必藏在岗位描述里。</small></label>
              <label>必须包含<input value={props.draft.locked || ""} onChange={event => props.onDraft("locked", event.target.value)} placeholder="Java，Spring Boot" /></label>
              <label>优先包含<input value={props.draft.include || ""} onChange={event => props.onDraft("include", event.target.value)} placeholder="微服务，支付系统" /></label>
              <label>排除关键词<input value={props.draft.exclude || ""} onChange={event => props.onDraft("exclude", event.target.value)} placeholder="外包，销售，保险" /></label>
            </div>
            <div className="locked-preview">
              <span>本轮核心词</span>
              <div>{csv(props.draft.roles || "").map(item => <mark key={item}>{item}<small>锁定</small></mark>)}</div>
            </div>
          </section>

          <section className="direction-block">
            <div className="direction-block-head"><div><span>可随时调整</span><h2>搜索扩展</h2></div></div>
            <label className="wide-label">已接受的岗位别名<input value={props.draft.aliases || ""} onChange={event => props.onDraft("aliases", event.target.value)} placeholder="大模型应用开发，服务端开发" /></label>
            <label className="wide-label">探索关键词<input value={props.draft.suggested || ""} onChange={event => props.onDraft("suggested", event.target.value)} placeholder="RAG，Agent，LLM" /></label>
            <div className="search-mode-grid">
              {(Object.keys(modeCopy) as Array<keyof typeof modeCopy>).map(mode => (
                <button key={mode} className={props.draft.searchMode === mode ? "active" : ""} onClick={() => props.onDraft("searchMode", mode)}>
                  <strong>{modeCopy[mode][0]}</strong><small>{modeCopy[mode][1]}</small>
                </button>
              ))}
            </div>
            {props.preview && <details className="search-preview" open>
              <summary>查看系统实际会搜索什么</summary>
              <div className="search-preview-groups">
                <section><header><strong>招聘平台内关键词</strong><small>BOSS、猎聘、智联</small></header><div>{props.preview.platform_queries.slice(0, 12).map(query => <code key={query}>{query}</code>)}</div><p>城市、经验、求职类型等通过招聘网站的筛选项处理，不拼入关键词，也不添加“招聘”。</p></section>
                <section><header><strong>公开网页搜索词</strong><small>招聘官网与公开岗位页</small></header><div>{props.preview.public_queries.slice(0, 12).map(query => <code key={query}>{query}</code>)}</div><p>公开网页搜索会保留城市和“招聘”，用来定位公司招聘官网与岗位页。</p></section>
              </div>
              {props.preview.exclude_keywords.length > 0 && <p>结果整理时排除：{props.preview.exclude_keywords.join("、")}</p>}
              <small>这里显示上次保存后的搜索边界；修改后保存即可更新。</small>
            </details>}
          </section>

          <details className="direction-constraints">
            <summary><span><strong>更多筛选条件</strong><small>薪资、经验、学历、行业与工作方式</small></span><em>可选</em></summary>
            <div className="constraint-grid">
              <label>最低月薪（K）<input type="number" min="0" value={props.draft.salaryMin || ""} onChange={event => props.onDraft("salaryMin", event.target.value)} placeholder="20" /></label>
              <label>最高月薪（K）<input type="number" min="0" value={props.draft.salaryMax || ""} onChange={event => props.onDraft("salaryMax", event.target.value)} placeholder="35" /></label>
              <fieldset className="multi-choice-field"><legend>工作经验（可多选）</legend><div>{experienceOptions.map(value => <label className={csv(props.draft.experience || "").includes(value) ? "selected" : ""} key={value}><input type="checkbox" checked={csv(props.draft.experience || "").includes(value)} onChange={() => toggleMulti("experience", value)} />{value}</label>)}</div><small>选择多个区间时，岗位满足其中任意一项即可。</small></fieldset>
              <label>本人学历<select value={props.draft.education || ""} onChange={event => props.onDraft("education", event.target.value)}><option value="">不限制</option><option value="大专">大专</option><option value="本科">本科</option><option value="硕士">硕士</option><option value="博士">博士</option></select></label>
              <fieldset className="multi-choice-field"><legend>求职类型（可多选）</legend><div>{candidateTypeOptions.map(value => <label className={csv(props.draft.candidateType || "").includes(value) ? "selected" : ""} key={value}><input type="checkbox" checked={csv(props.draft.candidateType || "").includes(value)} onChange={() => toggleMulti("candidateType", value)} />{value}</label>)}</div><small>可以同时搜索社招、校招和实习入口。</small></fieldset>
              <label>职位性质筛选词<select value={props.draft.jobType || ""} onChange={event => props.onDraft("jobType", event.target.value)}>{jobTypeOptions.map(value => <option key={value || "any"} value={value}>{value || "不限制"}</option>)}</select><small>全职、兼职或实习。</small></label>
              <label>目标行业<input value={props.draft.industries || ""} onChange={event => props.onDraft("industries", event.target.value)} placeholder="互联网，金融科技" /></label>
              <label>公司规模<input value={props.draft.companySizes || ""} onChange={event => props.onDraft("companySizes", event.target.value)} placeholder="100-499人，1000人以上" /></label>
              <label>工作方式<input value={props.draft.workModes || ""} onChange={event => props.onDraft("workModes", event.target.value)} placeholder="现场，混合，远程" /></label>
            </div>
            <p>只有岗位原文中明确提供的信息才会参与判断；信息缺失不会被当成不匹配。</p>
          </details>

          <section className="direction-block automation-block">
            <div className="direction-block-head">
              <div><span>程序打开时在本机执行</span><h2>每日值班</h2></div>
              <label className="duty-switch"><input type="checkbox" checked={duty.enabled} onChange={event => setDuty({ ...duty, enabled: event.target.checked })} /><span>{duty.enabled ? "已开启" : "未开启"}</span></label>
            </div>
            <div className="duty-grid">
              <label>每天几点检查<input type="time" value={duty.run_time_local} onChange={event => setDuty({ ...duty, run_time_local: event.target.value })} /></label>
              <label className="check-row"><input type="checkbox" checked={duty.include_public_search} onChange={event => setDuty({ ...duty, include_public_search: event.target.checked })} />公开网页与企业招聘官网</label>
              <label className="check-row"><input type="checkbox" checked={duty.include_platform_search} onChange={event => setDuty({ ...duty, include_platform_search: event.target.checked })} />BOSS、猎聘、智联浏览器任务</label>
            </div>
            <div className="duty-foot">
              <div><strong>{props.automation?.next_run_at ? `下次：${new Date(props.automation.next_run_at).toLocaleString()}` : "保存后开始值班"}</strong><small>{props.automation?.last_error ? `上次失败：${props.automation.last_error}` : "关闭本地后端后定时任务会暂停；重新打开后继续。"}</small></div>
              <div><button className="secondary-button" onClick={props.onRequestNotifications}>允许本机提醒</button><button onClick={() => props.onSaveAutomation(duty)} disabled={!props.activeId || props.busy === "automation"}>{props.busy === "automation" ? "保存中…" : "保存值班安排"}</button></div>
            </div>
            <p className="local-duty-note">提醒通过浏览器的本机通知显示，需你主动授权；没有第三方服务器，也不会把通知内容发到外部。</p>
          </section>

          <section className="direction-block suggestion-block" id="direction-suggestions">
            <div className="direction-block-head">
              <div><span>系统只建议，不替你决定</span><h2>从简历和岗位市场找更多表达</h2></div>
              <div className="suggestion-actions">
                <select value={props.selectedResumeId} onChange={event => props.onResume(event.target.value)}>
                  <option value="">选择一份简历</option>
                  {props.resumes.map(item => <option key={item.id} value={item.id}>{resumeLabel(item)}</option>)}
                </select>
                {props.resumes.length ? <button className="secondary-button" onClick={() => requestSuggestions()} disabled={!props.selectedResumeId || props.busy === "suggest"}>{props.busy === "suggest" ? "分析中…" : "生成建议"}</button> : <button className="secondary-button" onClick={props.onNavigateResume}>先导入简历</button>}
              </div>
            </div>
            <div className="suggestion-list">
              {props.suggestions.map(item => (
                <article key={`${item.kind}-${item.value}`}>
                  <div><span>{sourceCopy[item.source]}</span><h3>{item.value}</h3><p>{item.reason}</p></div>
                  <div><button onClick={() => props.onAccept(item)}>加入</button><button className="text-button" onClick={() => props.onDismiss(item)}>忽略</button></div>
                </article>
              ))}
              {!props.suggestions.length && <div className="suggestion-empty">{suggestionNotice || "选择简历后生成建议。没有 AI Key 也可以使用本地规则完成初步推荐。"}</div>}
            </div>
          </section>

          <footer className="direction-savebar"><p>系统实际使用的搜索词始终可以在每次运行详情中查看。</p><button onClick={props.onSave} disabled={!csv(props.draft.roles || "").length || props.busy === "save"}>{props.busy === "save" ? "正在保存…" : "保存求职方向"}</button></footer>
        </main>
      </div>
    </div>
  );
}
