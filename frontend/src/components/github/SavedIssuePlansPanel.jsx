import { useCallback, useEffect, useState } from "react";
import { apiJson } from "../../services/api";

export default function SavedIssuePlansPanel({ githubAuth, onSelectPlan }) {
  const [plans, setPlans] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [decidingId, setDecidingId] = useState("");

  const loadPlans = useCallback(async () => {
    if (!githubAuth.connected) {
      setPlans([]);
      setSelectedDetail(null);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const data = await apiJson("/auth/github/issue-plans", {
        credentials: "include",
        cache: "no-store",
      });
      setPlans(Array.isArray(data.plans) ? data.plans : []);
    } catch (err) {
      setError(err.message || "Could not load saved GitHub issue plans.");
    } finally {
      setLoading(false);
    }
  }, [githubAuth.connected]);

  useEffect(() => {
    if (!githubAuth.connected) {
      return undefined;
    }
    let cancelled = false;
    apiJson("/auth/github/issue-plans", {
      credentials: "include",
      cache: "no-store",
    })
      .then((data) => {
        if (!cancelled) {
          setPlans(Array.isArray(data.plans) ? data.plans : []);
          setError("");
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err.message || "Could not load saved GitHub issue plans.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [githubAuth.connected]);

  const openPlan = async (planId) => {
    setError("");
    try {
      const detail = await apiJson(`/auth/github/issue-plans/${planId}`, {
        credentials: "include",
        cache: "no-store",
      });
      setSelectedDetail(detail);
      if (onSelectPlan) onSelectPlan(detail);
    } catch (err) {
      setError(err.message || "Could not load issue plan details.");
    }
  };

  const decidePlan = async (planId, decision) => {
    if (!githubAuth.csrfToken) return;
    setDecidingId(planId);
    setError("");
    try {
      const updated = await apiJson(`/auth/github/issue-plans/${planId}/decision`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": githubAuth.csrfToken,
        },
        body: JSON.stringify({ decision }),
      });
      setSelectedDetail(updated);
      await loadPlans();
      if (onSelectPlan) onSelectPlan(updated);
    } catch (err) {
      setError(err.message || "Could not update issue plan status.");
    } finally {
      setDecidingId("");
    }
  };

  if (!githubAuth.connected) {
    return (
      <section className="welcome">
        <h2>Saved GitHub Issue Plans</h2>
        <p>Connect your GitHub account to view your owner-scoped issue plans.</p>
      </section>
    );
  }

  return (
    <section className="welcome" aria-labelledby="saved-plans-title">
      <div className="explorer-header">
        <div>
          <h2 id="saved-plans-title">Saved GitHub Issue Plans</h2>
          <p>Previously generated plans persisted per authenticated GitHub owner (up to 10 most recent).</p>
        </div>
        <button type="button" className="secondary-button" onClick={loadPlans} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh plans"}
        </button>
      </div>

      {error && (
        <div className="error-message" role="alert">
          <strong>Issue plans error:</strong> {error}
        </div>
      )}

      {loading && plans.length === 0 && <p role="status">Loading saved issue plans…</p>}

      {!loading && plans.length === 0 && !error && (
        <p className="findings-empty">No saved GitHub issue plans yet. Analyze an issue from the Dashboard to create one.</p>
      )}

      {plans.length > 0 && (
        <ul className="github-issue-list">
          {plans.map((item) => (
            <li key={item.plan_id} className="github-issue-item">
              <div>
                <strong>
                  #{item.issue_number} {item.plan?.issue_title || "GitHub Issue"}
                </strong>
                <p>
                  {item.plan?.repository_name || `Repository ${item.repository_id}`} · Commit{" "}
                  <code>{String(item.analyzed_commit_sha || "").slice(0, 10)}</code>
                </p>
                <span>
                  Status: <strong>{item.status}</strong> · Plan ID: <code>{item.plan_id.slice(0, 10)}</code>
                </span>
              </div>
              <div className="button-row">
                <button type="button" className="secondary-button" onClick={() => openPlan(item.plan_id)}>
                  View plan
                </button>
                {item.status === "Awaiting approval" && (
                  <>
                    <button
                      type="button"
                      className="approve-button"
                      disabled={decidingId === item.plan_id || !githubAuth.csrfToken}
                      onClick={() => decidePlan(item.plan_id, "approve")}
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={decidingId === item.plan_id || !githubAuth.csrfToken}
                      onClick={() => decidePlan(item.plan_id, "reject")}
                    >
                      Reject
                    </button>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      {selectedDetail && (
        <article className="ai-result" style={{ marginTop: "18px" }}>
          <h3>
            #{selectedDetail.issue_number} {selectedDetail.plan?.issue_title} ({selectedDetail.status})
          </h3>
          <p><strong>Problem & outcome:</strong> {selectedDetail.plan?.problem_and_expected_outcome}</p>
          <h4>Implementation steps</h4>
          <ol>
            {(selectedDetail.plan?.implementation_steps || []).map((step) => (
              <li key={step.order}>{step.action}</li>
            ))}
          </ol>
          {selectedDetail.plan?.potentially_affected_files?.length > 0 && (
            <>
              <h4>Potentially affected files</h4>
              <ul>
                {selectedDetail.plan.potentially_affected_files.map((file) => (
                  <li key={file.path}>
                    <code>{file.path}</code> — {file.reasoning}
                  </li>
                ))}
              </ul>
            </>
          )}
        </article>
      )}
    </section>
  );
}
