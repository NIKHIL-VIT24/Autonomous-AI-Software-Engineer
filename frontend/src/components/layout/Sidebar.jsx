const NAV_ITEMS = [
  { id: "dashboard", label: "Dashboard" },
  { id: "autonomous_workflow", label: "Autonomous Workflow" },
  { id: "repositories", label: "Repositories" },
  { id: "tasks", label: "Tasks" },
  { id: "code_review", label: "Code Reviews" },
  { id: "code_optimization", label: "Code Optimization" },
  { id: "security_scanner", label: "Security Scanner" },
  { id: "dependency_analyzer", label: "Dependency Analyzer" },
  { id: "unit_testing", label: "Unit Testing" },
  { id: "project_health", label: "Project Health" },
  { id: "auto_bug_fix", label: "AI Auto Bug Fixing" },
  { id: "documentation", label: "Documentation" },
  { id: "settings", label: "Settings" },
];

export default function Sidebar({ activeView, onSelectView }) {
  return (
    <aside className="sidebar">
      <h2>DevPilot AI</h2>
      <p className="subtitle">AI Software Engineer</p>

      <nav aria-label="Primary navigation">
        {NAV_ITEMS.map((item) => (
          <p
            key={item.id}
            className={activeView === item.id ? "active" : ""}
            onClick={() => onSelectView(item.id)}
            role="button"
            tabIndex={0}
            aria-current={activeView === item.id ? "page" : undefined}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onSelectView(item.id);
              }
            }}
            style={{ cursor: "pointer" }}
          >
            {item.label}
          </p>
        ))}
      </nav>
    </aside>
  );
}
