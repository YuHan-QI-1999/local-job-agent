export type AppView = "home" | "search" | "targets" | "resume" | "prepare" | "apply" | "library" | "settings";

type AppShellProps = {
  activeView: AppView;
  onNavigate: (view: AppView) => void;
  counts: { jobs: number; applications: number; waitingBrowser: number };
  children: any;
};

const flowItems: { id: AppView; label: string; note: string }[] = [
  { id: "search", label: "找岗位", note: "搜索、筛选与归档" },
  { id: "targets", label: "目标岗位", note: "匹配、面经与准备" },
  { id: "apply", label: "求职进度", note: "投递、面试与提醒" },
];

export function AppShell({ activeView, onNavigate, counts, children }: AppShellProps) {
  const navigate = (view: AppView) => {
    window.location.hash = view;
    onNavigate(view);
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button className="brand" onClick={() => navigate("home")} aria-label="返回概览">
          <span className="brand-mark">J·</span>
          <span><strong>求职档案</strong><small>Local job intelligence</small></span>
        </button>

        <nav aria-label="求职流程">
          <button className={`nav-home ${activeView === "home" ? "active" : ""}`} onClick={() => navigate("home")}>
            <span>概览</span><small>{counts.jobs} 个岗位</small>
          </button>
          <div className="flow-nav">
            {flowItems.map((item) => (
              <button key={item.id} className={activeView === item.id ? "active" : ""} onClick={() => navigate(item.id)}>
                <span className="flow-copy"><strong>{item.label}</strong><small>{item.note}</small></span>
                {item.id === "search" && counts.waitingBrowser > 0 && <span className="nav-badge">{counts.waitingBrowser}</span>}
                {item.id === "apply" && counts.applications > 0 && <span className="nav-badge neutral">{counts.applications}</span>}
              </button>
            ))}
          </div>
          <div className="nav-tools-label">工具与数据</div>
          <button className={activeView === "resume" ? "active tool-nav" : "tool-nav"} onClick={() => navigate("resume")}>
            <span>我的简历</span><small>事实、版本与经历</small>
          </button>
          <button className={activeView === "library" ? "active tool-nav" : "tool-nav"} onClick={() => navigate("library")}>
            <span>资料库</span><small>原文、快照与记忆</small>
          </button>
          <button className={activeView === "settings" ? "active tool-nav" : "tool-nav"} onClick={() => navigate("settings")}>
            <span>设置</span><small>模型、索引与来源</small>
          </button>
        </nav>

        <div className="local-note"><span className="status-dot" />数据保存在本机</div>
      </aside>
      <main className="workspace">{children}</main>
    </div>
  );
}
