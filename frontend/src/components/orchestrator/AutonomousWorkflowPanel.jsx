import { useEffect, useState } from "react";
import { apiJson } from "../../services/api";
import FindingsPanel from "../findings/FindingsPanel";
import RepairPreviewNotices from "../repair/RepairPreviewNotices";

const PIPELINE_STAGES = [
  "Task",
  "Plan",
  "Code",
  "Test",
  "Debug",
  "Repair",
  "Review",
  "Security",
  "GitHub PR",
];

export default function AutonomousWorkflowPanel({ selectedProject, onNavigate, onRecordActivity }) {
  const [task, setTask] = useState("");
  const [activeRun, setActiveRun] = useState(null);
  const [recentRuns, setRecentRuns] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [rollingBack, setRollingBack] = useState(false);
  const [rollbackResult, setRollbackResult] = useState(null);

  useEffect(() => {
    let cancelled = false;
    apiJson("/orchestrate/runs", { cache: "no-store" })
      .then((data) => {
        if (!cancelled) {
          setRecentRuns(Array.isArray(data.runs) ? data.runs : []);
        }
      })
      .catch(() => {
        // optional history refresh
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const refreshRuns = async () => {
    try {
      const data = await apiJson("/orchestrate/runs", { cache: "no-store" });
      setRecentRuns(Array.isArray(data.runs) ? data.runs : []);
    } catch {
      // ignore transient error
    }
  };

  const handleStart = async () => {
    if (!selectedProject?.project_id || task.trim().length < 3) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const run = await apiJson("/orchestrate/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
          task: task.trim(),
        }),
      });
      setActiveRun(run);
      setNotice("Plan created. Review and explicitly approve before checks run.");
      onRecordActivity?.(`Started autonomous run ${run.run_id.slice(0, 8)} on ${selectedProject.project_name}`);
      await refreshRuns();
    } catch (err) {
      setError(err.message || "Could not start autonomous workflow.");
    } finally {
      setLoading(false);
    }
  };

  const handleAdvance = async ({ approved = false, cancel = false }) => {
    if (!activeRun?.run_id) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiJson(`/orchestrate/runs/${activeRun.run_id}/advance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved, cancel }),
      });
      setActiveRun(updated);
      setNotice(cancel ? "Workflow cancelled by user." : `Workflow advanced to '${updated.status}'.`);
      onRecordActivity?.(`Autonomous run ${updated.run_id.slice(0, 8)} -> ${updated.status}`);
      await refreshRuns();
    } catch (err) {
      setError(err.message || "Could not advance autonomous workflow.");
    } finally {
      setLoading(false);
    }
  };

  const handleLoadRun = async (runId) => {
    setError("");
    setRollbackResult(null);
    try {
      const data = await apiJson(`/orchestrate/runs/${runId}`, { cache: "no-store" });
      setActiveRun(data);
    } catch (err) {
      setError(err.message || "Could not load orchestration run.");
    }
  };

  const handleRollbackRepair = async () => {
    const repairId = activeRun?.repair_apply_result?.repair_id;
    const projectId = activeRun?.project_id;
    if (!repairId || !projectId) return;
    if (!window.confirm("Roll back the applied repair from its verified backup?")) return;
    setRollingBack(true);
    setError("");
    setNotice("");
    try {
      const result = await apiJson("/rollback-repair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: projectId, repair_id: repairId }),
      });
      setRollbackResult(result);
      setNotice(result.message || "Repair changes rolled back successfully.");
      onRecordActivity?.(`Rolled back repair ${repairId.slice(0, 8)} for run ${activeRun.run_id.slice(0, 8)}`);
    } catch (err) {
      setError(err.message || "Could not roll back repair changes.");
    } finally {
      setRollingBack(false);
    }
  };

  return (
    <section className="welcome" aria-labelledby="autonomous-workflow-title">
      <h2 id="autonomous-workflow-title">Autonomous Engineering Workflow</h2>
      <p>
        End-to-end approval-gated pipeline connecting planning, testing, repair, code review,
        security scanning, dependency analysis, and GitHub pull request readiness.
      </p>

      <div className="pipeline-strip" aria-label="Workflow stages">
        {PIPELINE_STAGES.map((stage) => (
          <span key={stage} className="pipeline-pill">
            {stage}
          </span>
        ))}
      </div>

      <div className="task-form" style={{ marginTop: "16px" }}>
        <h3>1. Start New Autonomous Run</h3>
        {selectedProject ? (
          <p>
            <strong>Project:</strong> {selectedProject.project_name} (<code>{selectedProject.project_id}</code>)
          </p>
        ) : (
          <p className="error-message">
            Select a generated project in Dashboard or Repositories first.
          </p>
        )}

        <label htmlFor="orchestrate-task">Engineering Task</label>
        <textarea
          id="orchestrate-task"
          rows={3}
          value={task}
          onChange={(e) => setTask(e.target.value)}
          placeholder="Example: Review, test, repair any failing checks, and prepare this project for a GitHub PR..."
          disabled={loading}
        />

        <div className="button-row">
          <button
            type="button"
            onClick={handleStart}
            disabled={loading || !selectedProject?.project_id || task.trim().length < 3}
          >
            {loading ? "Working…" : "Start Plan & Workflow"}
          </button>
        </div>
      </div>

      {error && (
        <div className="error-message" role="alert">
          <strong>Workflow error:</strong> {error}
        </div>
      )}
      {notice && <p className="approval-message" role="status">{notice}</p>}

      {activeRun && (
        <section className="ai-result" style={{ marginTop: "20px" }}>
          <div className="findings-header">
            <div>
              <h3>Run <code>{activeRun.run_id.slice(0, 10)}</code> — {activeRun.project_name}</h3>
              <p className="findings-subtitle">
                Status: <strong>{activeRun.status}</strong> · Stage: <strong>{activeRun.current_stage}</strong> · Files indexed: {activeRun.files_total}
              </p>
            </div>
            <span
              className="finding-badge"
              style={{
                color: activeRun.isolation?.sandboxed ? "#86efac" : "#fde68a",
                border: `1px solid ${activeRun.isolation?.sandboxed ? "#22c55e" : "#f59e0b"}`,
                background: "rgba(15, 23, 42, 0.5)",
              }}
            >
              {activeRun.isolation?.sandboxed ? "Docker Sandbox" : "Host Subprocess Fallback"}
            </span>
          </div>

          {!activeRun.isolation?.sandboxed && activeRun.isolation?.warning && (
            <p className="run-security-note">{activeRun.isolation.warning}</p>
          )}

          {activeRun.plan && (
            <details open>
              <summary style={{ cursor: "pointer", fontWeight: 700 }}>Implementation Plan</summary>
              <pre>{activeRun.plan}</pre>
            </details>
          )}

          {activeRun.repair_preview && (
            <div className="repair-change">
              <h4>
                {activeRun.repair_preview.status === "no_eligible_repair_targets"
                  ? "Manual Fix Required — No Eligible Repair Targets"
                  : activeRun.repair_preview.files_changed > 0
                    ? "Repair Preview Ready"
                    : "Repair Preview — No Changes Proposed"}
              </h4>
              <p>{activeRun.repair_preview.summary}</p>
              <p><strong>Proposed files changed:</strong> {activeRun.repair_preview.files_changed}</p>
              {activeRun.repair_preview.repair_id && (
                <p><strong>Repair ID:</strong> <code>{activeRun.repair_preview.repair_id}</code></p>
              )}
              <RepairPreviewNotices preview={activeRun.repair_preview} />
            </div>
          )}

          {activeRun.steps?.length > 0 && (
            <div style={{ marginTop: "14px" }}>
              <h4>Execution Progress</h4>
              <ul className="github-issue-list">
                {activeRun.steps.map((step, idx) => (
                  <li key={`${step.step}-${idx}`} className="github-issue-item">
                    <div>
                      <strong>{step.step}</strong> ({step.status})
                      <p>{step.summary}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {activeRun.status === "awaiting_plan_approval" && (
            <div className="repair-approval-controls">
              <h3>Plan Approval Required</h3>
              <div className="button-row">
                <button type="button" className="approve-button" disabled={loading} onClick={() => handleAdvance({ approved: true })}>
                  Approve Plan & Run Checks
                </button>
                <button type="button" className="secondary-button" disabled={loading} onClick={() => handleAdvance({ cancel: true })}>
                  Cancel Run
                </button>
              </div>
            </div>
          )}

          {activeRun.status === "awaiting_repair_approval" && (
            <div className="repair-approval-controls">
              <h3>Repair Approval Required</h3>
              <div className="button-row">
                <button type="button" className="approve-button" disabled={loading} onClick={() => handleAdvance({ approved: true })}>
                  Approve Repair, Apply & Verify
                </button>
                <button type="button" className="secondary-button" disabled={loading} onClick={() => handleAdvance({ cancel: true })}>
                  Cancel Run
                </button>
              </div>
            </div>
          )}

          {activeRun.status === "repair_verification_failed" && (
            <div className="repair-approval-controls" style={{ borderColor: "#ef4444", background: "rgba(239, 68, 68, 0.08)" }}>
              <h3 style={{ color: "#f87171" }}>Post-Repair Verification Failed</h3>
              <p>
                The applied repair did not pass automated pytest verification. You may roll back
                the modified files from the preserved backup after hash verification.
              </p>
              {rollbackResult ? (
                <p className="approval-message" role="status">
                  {rollbackResult.message} Restored:{" "}
                  {(rollbackResult.restored_files || []).join(", ")}.
                </p>
              ) : (
                <button
                  type="button"
                  className="generate-project-button"
                  disabled={rollingBack || loading || !activeRun.repair_apply_result?.repair_id}
                  onClick={handleRollbackRepair}
                >
                  {rollingBack ? "Rolling Back…" : "Rollback Repair Changes"}
                </button>
              )}
            </div>
          )}

          {activeRun.status === "completed_verified" && (
            <div className="repair-approval-controls">
              <h3>Verified & Ready for GitHub PR</h3>
              <p>
                Checks and verification passed. Proceed to Repositories to create a non-default branch,
                commit approved changes, and open a pull request (manual merge only).
              </p>
              <button type="button" onClick={() => onNavigate("repositories")}>
                Open GitHub Branch & PR Workflow
              </button>
            </div>
          )}

          {Array.isArray(activeRun.findings) && activeRun.findings.length > 0 && (
            <FindingsPanel
              title="Run Canonical Findings"
              findings={activeRun.findings}
              emptyMessage="No findings reported."
            />
          )}
        </section>
      )}

      {recentRuns.length > 0 && (
        <div className="ai-result" style={{ marginTop: "20px" }}>
          <h3>Recent Orchestration Runs</h3>
          <ul className="github-issue-list">
            {recentRuns.map((run) => (
              <li key={run.run_id} className="github-issue-item">
                <div>
                  <strong>{run.project_name}</strong> — {run.status}
                  <p>{run.task}</p>
                </div>
                <button type="button" className="secondary-button" onClick={() => handleLoadRun(run.run_id)}>
                  Inspect
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
