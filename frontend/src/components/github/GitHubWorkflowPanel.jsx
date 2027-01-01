import { useCallback, useEffect, useState } from "react";
import { apiJson } from "../../services/api";

export default function GitHubWorkflowPanel({ githubAuth, githubSelection }) {
  const [branches, setBranches] = useState([]);
  const [defaultBranch, setDefaultBranch] = useState("");
  const [baseBranch, setBaseBranch] = useState("");
  const [newBranchName, setNewBranchName] = useState("");
  const [activeDevBranch, setActiveDevBranch] = useState("");
  const activeDevBranchMeta = branches.find((branch) => branch.name === activeDevBranch) || null;
  const expectedHeadSha = activeDevBranchMeta?.commit_sha || "";

  const [codeChanges, setCodeChanges] = useState([]);
  const [selectedChangeId, setSelectedChangeId] = useState("");
  const [selectedChangeDetail, setSelectedChangeDetail] = useState(null);

  const [commitMessage, setCommitMessage] = useState("");
  const [commitApproved, setCommitApproved] = useState(false);

  const [prTitle, setPrTitle] = useState("");
  const [prBody, setPrBody] = useState("");
  const [prConfirmed, setPrConfirmed] = useState(false);
  const [pullRequests, setPullRequests] = useState([]);
  const [inspectedPr, setInspectedPr] = useState(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const csrfHeaders = {
    "Content-Type": "application/json",
    "X-CSRF-Token": githubAuth.csrfToken || "",
  };

  const refreshAll = useCallback(async () => {
    if (!githubAuth.connected || !githubSelection) return;
    setLoading(true);
    setError("");
    try {
      const opts = { credentials: "include", cache: "no-store" };
      const [branchData, changeData, prData] = await Promise.all([
        apiJson("/auth/github/branches", opts),
        apiJson(`/auth/github/issue-code-changes?repository_id=${githubSelection.repository_id}`, opts),
        apiJson(`/auth/github/pull-requests?repository_id=${githubSelection.repository_id}`, opts),
      ]);
      const branchList = Array.isArray(branchData.branches) ? branchData.branches : [];
      setBranches(branchList);
      setDefaultBranch(branchData.default_branch || "");
      setBaseBranch((prev) => prev || branchData.default_branch || branchList[0]?.name || "");
      setCodeChanges(Array.isArray(changeData.code_changes) ? changeData.code_changes : []);
      setPullRequests(Array.isArray(prData.pull_requests) ? prData.pull_requests : []);
    } catch (err) {
      setError(err.message || "Could not load GitHub workflow state.");
    } finally {
      setLoading(false);
    }
  }, [githubAuth.connected, githubSelection]);

  useEffect(() => {
    if (!githubAuth.connected || !githubSelection) return undefined;
    let cancelled = false;
    const opts = { credentials: "include", cache: "no-store" };
    Promise.all([
      apiJson("/auth/github/branches", opts),
      apiJson(`/auth/github/issue-code-changes?repository_id=${githubSelection.repository_id}`, opts),
      apiJson(`/auth/github/pull-requests?repository_id=${githubSelection.repository_id}`, opts),
    ])
      .then(([branchData, changeData, prData]) => {
        if (cancelled) return;
        const branchList = Array.isArray(branchData.branches) ? branchData.branches : [];
        setBranches(branchList);
        setDefaultBranch(branchData.default_branch || "");
        setBaseBranch(branchData.default_branch || branchList[0]?.name || "");
        setCodeChanges(Array.isArray(changeData.code_changes) ? changeData.code_changes : []);
        setPullRequests(Array.isArray(prData.pull_requests) ? prData.pull_requests : []);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || "Could not load GitHub workflow state.");
      });
    return () => {
      cancelled = true;
    };
  }, [githubAuth.connected, githubSelection]);

  const handleLoadChange = async (changeId) => {
    setSelectedChangeId(changeId);
    setCommitApproved(false);
    setPrConfirmed(false);
    setError("");
    if (!changeId) {
      setSelectedChangeDetail(null);
      return;
    }
    try {
      const detail = await apiJson(`/auth/github/issue-code-changes/${changeId}`, {
        credentials: "include",
        cache: "no-store",
      });
      setSelectedChangeDetail(detail);
    } catch (err) {
      setError(err.message || "Could not load code-change details.");
    }
  };

  const handleCreateBranch = async () => {
    if (!newBranchName.trim() || !baseBranch) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const created = await apiJson("/auth/github/branches", {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: csrfHeaders,
        body: JSON.stringify({
          branch_name: newBranchName.trim(),
          base_branch: baseBranch,
        }),
      });
      setActiveDevBranch(created.branch_name);
      setNewBranchName("");
      setNotice(`Branch '${created.branch_name}' created from '${created.base_branch}'.`);
      await refreshAll();
    } catch (err) {
      setError(err.message || "Could not create development branch.");
    } finally {
      setLoading(false);
    }
  };

  const handleRollbackChange = async (changeId) => {
    if (!window.confirm("Roll back this applied workspace code change from verified backups?")) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const result = await apiJson(`/auth/github/issue-code-changes/${changeId}/rollback`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: csrfHeaders,
        body: JSON.stringify({ confirmed: true }),
      });
      setNotice(result.message || "Code change rolled back.");
      await refreshAll();
      if (selectedChangeId === changeId) {
        await handleLoadChange(changeId);
      }
    } catch (err) {
      setError(err.message || "Could not roll back code change.");
    } finally {
      setLoading(false);
    }
  };

  const handleCommitPush = async () => {
    if (!selectedChangeId || !activeDevBranch || !baseBranch || !commitApproved) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const result = await apiJson(`/auth/github/issue-code-changes/${selectedChangeId}/commit-push`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: csrfHeaders,
        body: JSON.stringify({
          branch_name: activeDevBranch,
          base_branch: baseBranch,
          commit_message: commitMessage.trim() || undefined,
          expected_head_sha: expectedHeadSha || undefined,
          approved: true,
        }),
      });
      setCommitApproved(false);
      setNotice(`Committed (${String(result.commit_sha || "").slice(0, 10)}) and pushed to '${result.branch_name}'.`);
      await refreshAll();
    } catch (err) {
      const msg = err.message || "Commit and push failed.";
      setError(
        /moved|conflict|409/i.test(msg)
          ? `${msg} Refresh the workflow branches to review the latest head SHA before retrying.`
          : msg
      );
    } finally {
      setLoading(false);
    }
  };

  const handleCreatePr = async () => {
    if (!selectedChangeId || !activeDevBranch || !baseBranch || !prConfirmed) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const pr = await apiJson("/auth/github/pull-requests", {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: csrfHeaders,
        body: JSON.stringify({
          change_id: selectedChangeId,
          branch_name: activeDevBranch,
          base_branch: baseBranch,
          title: prTitle.trim() || undefined,
          body: prBody.trim() || undefined,
          confirmed: true,
        }),
      });
      setPrConfirmed(false);
      setNotice(`Pull request #${pr.pr_number} created. DevPilot never merges PRs automatically.`);
      await refreshAll();
    } catch (err) {
      setError(err.message || "Pull request creation failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleInspectPr = async (prNumber) => {
    setError("");
    try {
      const live = await apiJson(`/auth/github/pull-requests/${prNumber}`, {
        credentials: "include",
        cache: "no-store",
      });
      setInspectedPr(live);
    } catch (err) {
      setError(err.message || "Could not fetch pull request status.");
    }
  };

  if (!githubAuth.connected || !githubSelection) {
    return (
      <section className="welcome">
        <h2>Branch, Commit & Pull Request Workflow</h2>
        <p>Connect GitHub and select a repository to create branches, push approved changes, and open pull requests.</p>
      </section>
    );
  }

  return (
    <section className="welcome" aria-labelledby="github-workflow-title">
      <div className="explorer-header">
        <div>
          <h2 id="github-workflow-title">Branch, Commit & PR Workflow: {githubSelection.full_repository_name}</h2>
          <p>
            Default branch <code>{defaultBranch || "unknown"}</code> is protected from direct edits.
            Pull requests are never auto-merged.
          </p>
        </div>
        <button type="button" className="secondary-button" onClick={refreshAll} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh Workflow"}
        </button>
      </div>

      {error && (
        <div className="error-message" role="alert">
          <strong>Workflow error:</strong> {error}
        </div>
      )}
      {notice && <p className="approval-message" role="status">{notice}</p>}

      <div className="ai-result">
        <h3>1. Base Branch & Development Branch</h3>
        <div className="findings-filters" style={{ marginBottom: "12px" }}>
          <label>
            Base branch
            <select value={baseBranch} onChange={(e) => setBaseBranch(e.target.value)}>
              {branches.map((branch) => (
                <option key={branch.name} value={branch.name}>
                  {branch.name}{branch.is_default ? " (default)" : ""}
                </option>
              ))}
            </select>
          </label>
          <label>
            Active development branch
            <select value={activeDevBranch} onChange={(e) => setActiveDevBranch(e.target.value)}>
              <option value="">Select branch…</option>
              {branches
                .filter((branch) => !branch.is_default)
                .map((branch) => (
                  <option key={branch.name} value={branch.name}>
                    {branch.name}
                  </option>
                ))}
            </select>
          </label>
        </div>

        <div className="button-row">
          <input
            type="text"
            value={newBranchName}
            onChange={(e) => setNewBranchName(e.target.value)}
            placeholder="feat/issue-12-fix"
            aria-label="New development branch name"
            style={{ minWidth: "220px", padding: "8px 10px", borderRadius: "8px", border: "1px solid #34445e", background: "#0b1425", color: "#fff" }}
          />
          <button
            type="button"
            onClick={handleCreateBranch}
            disabled={loading || !newBranchName.trim() || !baseBranch || !githubAuth.csrfToken}
          >
            Create Development Branch
          </button>
        </div>
      </div>

      <div className="ai-result">
        <h3>2. Code-Change History & Manual Rollback</h3>
        {codeChanges.length === 0 ? (
          <p className="findings-empty">No saved code-change operations for this repository yet.</p>
        ) : (
          <ul className="github-issue-list">
            {codeChanges.map((item) => (
              <li key={item.change_id} className="github-issue-item">
                <div>
                  <strong>Change {item.change_id.slice(0, 10)} (Issue #{item.issue_number})</strong>
                  <p>
                    Status: <strong>{item.status}</strong>
                    {item.rollback_status ? ` · Rollback: ${item.rollback_status}` : ""}
                  </p>
                  <span>Commit base: <code>{String(item.analyzed_commit_sha || "").slice(0, 10)}</code></span>
                </div>
                <div className="button-row">
                  <button type="button" className="secondary-button" onClick={() => handleLoadChange(item.change_id)}>
                    Select
                  </button>
                  {item.status === "Applied" && item.rollback_status !== "rolled_back" && (
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={loading || !githubAuth.csrfToken}
                      onClick={() => handleRollbackChange(item.change_id)}
                    >
                      Rollback
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {selectedChangeDetail && (
        <div className="ai-result">
          <h3>3. Commit & Push Preview (Approved Files Only)</h3>
          <p>
            <strong>Selected change:</strong> <code>{selectedChangeDetail.change_id}</code> ({selectedChangeDetail.status})
            {" · "}
            <strong>Target branch:</strong> <code>{activeDevBranch || "none selected"}</code>
            {expectedHeadSha && (
              <>
                {" · "}
                <strong>Expected head SHA:</strong> <code>{expectedHeadSha.slice(0, 12)}</code>
              </>
            )}
          </p>
          <ul>
            {(selectedChangeDetail.changes || []).map((file) => (
              <li key={file.path}>
                <code>{file.path}</code> ({file.change_type}) — {file.explanation}
              </li>
            ))}
          </ul>
          <input
            type="text"
            value={commitMessage}
            onChange={(e) => setCommitMessage(e.target.value)}
            placeholder="Optional custom commit message"
            style={{ width: "100%", padding: "9px 12px", marginTop: "8px", borderRadius: "8px", border: "1px solid #34445e", background: "#0b1425", color: "#fff" }}
          />
          <label style={{ display: "flex", gap: "8px", alignItems: "center", marginTop: "10px" }}>
            <input type="checkbox" checked={commitApproved} onChange={(e) => setCommitApproved(e.target.checked)} />
            I confirm committing only these approved files to <code>{activeDevBranch || "a non-default branch"}</code> (no force-push).
          </label>
          <div className="button-row" style={{ marginTop: "10px" }}>
            <button
              type="button"
              className="approve-button"
              disabled={loading || !commitApproved || !activeDevBranch || selectedChangeDetail.status !== "Applied"}
              onClick={handleCommitPush}
            >
              Commit & Push Approved Changes
            </button>
          </div>
        </div>
      )}

      <div className="ai-result">
        <h3>4. Create Pull Request (Manual Merge Only)</h3>
        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          <input
            type="text"
            value={prTitle}
            onChange={(e) => setPrTitle(e.target.value)}
            placeholder="Optional PR title (defaults to issue summary)"
            style={{ padding: "9px 12px", borderRadius: "8px", border: "1px solid #34445e", background: "#0b1425", color: "#fff" }}
          />
          <textarea
            rows={3}
            value={prBody}
            onChange={(e) => setPrBody(e.target.value)}
            placeholder="Optional PR description"
            style={{ padding: "9px 12px", borderRadius: "8px", border: "1px solid #34445e", background: "#0b1425", color: "#fff" }}
          />
          <label style={{ display: "flex", gap: "8px", alignItems: "center" }}>
            <input type="checkbox" checked={prConfirmed} onChange={(e) => setPrConfirmed(e.target.checked)} />
            I confirm creating a pull request from <code>{activeDevBranch || "source branch"}</code> into <code>{baseBranch || "base branch"}</code>. DevPilot will never merge it automatically.
          </label>
          <div className="button-row">
            <button
              type="button"
              className="approve-button"
              disabled={loading || !prConfirmed || !selectedChangeId || !activeDevBranch || !baseBranch}
              onClick={handleCreatePr}
            >
              Create Pull Request
            </button>
          </div>
        </div>
      </div>

      <div className="ai-result">
        <h3>5. Pull Request History & Live Status</h3>
        {pullRequests.length === 0 ? (
          <p className="findings-empty">No pull request workflows recorded yet.</p>
        ) : (
          <ul className="github-issue-list">
            {pullRequests.map((wf) => (
              <li key={wf.workflow_id} className="github-issue-item">
                <div>
                  <strong>
                    {wf.pr_number ? `PR #${wf.pr_number}: ${wf.pr_title}` : `Commit on ${wf.branch_name}`}
                  </strong>
                  <p>
                    {wf.branch_name} → {wf.base_branch} · Status: <strong>{wf.status}</strong>
                    {wf.pr_state ? ` (${wf.pr_state})` : ""}
                  </p>
                  {wf.pr_url && (
                    <a href={wf.pr_url} target="_blank" rel="noreferrer">View PR on GitHub</a>
                  )}
                </div>
                {wf.pr_number && (
                  <button type="button" className="secondary-button" onClick={() => handleInspectPr(wf.pr_number)}>
                    Refresh Live Status
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {inspectedPr && (
          <div className="card" style={{ marginTop: "12px" }}>
            <h4>Live PR #{inspectedPr.pr_number}: {inspectedPr.title}</h4>
            <p>
              State: <strong>{inspectedPr.state}</strong> · {inspectedPr.head_branch} → {inspectedPr.base_branch}
              {inspectedPr.mergeable_state ? ` · Mergeable: ${inspectedPr.mergeable_state}` : ""}
            </p>
            <p>Auto-merge disabled: <strong>Yes</strong></p>
          </div>
        )}
      </div>
    </section>
  );
}
