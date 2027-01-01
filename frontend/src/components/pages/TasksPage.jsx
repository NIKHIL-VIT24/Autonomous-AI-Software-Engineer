import SavedIssuePlansPanel from "../github/SavedIssuePlansPanel";

export default function TasksPage({ activityLog, githubAuth, onSelectPlan, onNavigate }) {
  return (
    <>
      <section className="welcome">
        <div className="explorer-header">
          <div>
            <h2>Session Activity History</h2>
            <p>
              Actions performed in this browser session. Persistent cross-session task history
              is planned for a later backend database phase.
            </p>
          </div>
          <button type="button" className="secondary-button" onClick={() => onNavigate("dashboard")}>
            Open Workspace
          </button>
        </div>

        {activityLog.length === 0 ? (
          <p className="findings-empty">
            No session actions recorded yet. Run a plan, project generation, health check, repair, or documentation preview to track activity here.
          </p>
        ) : (
          <ul className="github-issue-list">
            {activityLog.map((entry) => (
              <li key={entry.id} className="github-issue-item">
                <div>
                  <strong>{entry.action}</strong>
                  <span>{new Date(entry.timestamp).toLocaleTimeString()}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <SavedIssuePlansPanel githubAuth={githubAuth} onSelectPlan={onSelectPlan} />
    </>
  );
}
