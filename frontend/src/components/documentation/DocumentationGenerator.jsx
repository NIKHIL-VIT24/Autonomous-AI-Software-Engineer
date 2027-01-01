import { useState } from "react";
import { apiJson } from "../../services/api";

export default function DocumentationGenerator({ selectedProject, onFilesChanged, onRecordActivity }) {
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [rollingBack, setRollingBack] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(null);
  const [applyResult, setApplyResult] = useState(null);
  const [rollbackResult, setRollbackResult] = useState(null);
  const [notice, setNotice] = useState("");

  const handleGeneratePreview = async () => {
    if (!selectedProject?.project_id) {
      setError("Select a generated project first.");
      return;
    }
    setLoading(true);
    setError("");
    setNotice("");
    setPreview(null);
    setApplyResult(null);
    setRollbackResult(null);
    try {
      const data = await apiJson("/generate-documentation-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: selectedProject.project_id }),
      });
      setPreview(data);
      onRecordActivity?.(`Generated README preview for ${selectedProject.project_name}`);
    } catch (err) {
      setError(err.message || "Could not generate documentation preview.");
    } finally {
      setLoading(false);
    }
  };

  const handleApply = async () => {
    if (!preview?.doc_id) return;
    if (!window.confirm("Save this generated README.md? Any existing README.md will be backed up first.")) {
      return;
    }
    setApplying(true);
    setError("");
    setNotice("");
    try {
      const data = await apiJson("/apply-documentation", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ doc_id: preview.doc_id, approved: true }),
      });
      setApplyResult(data);
      setPreview(null);
      setNotice(data.message || "README.md saved.");
      onFilesChanged?.();
      onRecordActivity?.(`Applied README.md for ${selectedProject.project_name}`);
    } catch (err) {
      setError(err.message || "Could not apply documentation changes.");
    } finally {
      setApplying(false);
    }
  };

  const handleCancel = async () => {
    if (!preview?.doc_id) return;
    setApplying(true);
    setError("");
    setNotice("");
    try {
      const data = await apiJson("/apply-documentation", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ doc_id: preview.doc_id, approved: false }),
      });
      setPreview(null);
      setNotice(data.message || "Documentation preview discarded.");
    } catch (err) {
      setError(err.message || "Could not cancel documentation preview.");
    } finally {
      setApplying(false);
    }
  };

  const handleRollback = async () => {
    if (!selectedProject?.project_id || !applyResult?.doc_id) return;
    if (!window.confirm("Roll back this README.md change from the backup?")) return;
    setRollingBack(true);
    setError("");
    setNotice("");
    try {
      const data = await apiJson("/rollback-documentation", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
          doc_id: applyResult.doc_id,
        }),
      });
      setRollbackResult(data);
      setNotice(data.message || "Documentation rolled back.");
      onFilesChanged?.();
      onRecordActivity?.(`Rolled back README.md for ${selectedProject.project_name}`);
    } catch (err) {
      setError(err.message || "Could not roll back documentation.");
    } finally {
      setRollingBack(false);
    }
  };

  return (
    <section className="welcome">
      <h2>AI Documentation Generator (Preview-First)</h2>
      <p>
        Generate a complete <code>README.md</code> preview, compare against any existing README,
        and apply only after explicit approval with automatic backup and rollback support.
      </p>

      <div className="task-form">
        <h3>Selected Project</h3>
        {selectedProject ? (
          <div className="ai-result">
            <p><strong>Project:</strong> {selectedProject.project_name}</p>
            <p><strong>Project ID:</strong> {selectedProject.project_id}</p>
          </div>
        ) : (
          <p className="error-message">
            No project selected. Choose a generated project in Project Explorer or Repositories first.
          </p>
        )}

        <button
          type="button"
          onClick={handleGeneratePreview}
          disabled={!selectedProject || loading || applying || rollingBack}
        >
          {loading ? "Generating Preview…" : "1. Generate README Preview"}
        </button>
      </div>

      {error && (
        <div className="error-message" role="alert">
          <strong>Documentation error:</strong> {error}
        </div>
      )}
      {notice && <p className="approval-message" role="status">{notice}</p>}

      {preview && (
        <section className="ai-result repair-preview">
          <h2>README.md Preview Ready</h2>
          <p><strong>Preview ID:</strong> <code>{preview.doc_id}</code></p>
          <p className="approval-message">
            Preview only — no project files have been modified.
          </p>

          <div className="diff-grid">
            <div>
              <h3>{preview.existing_readme_found ? "Current README.md" : "No Existing README.md"}</h3>
              <pre>{preview.original_content ?? "(A new README.md will be created upon approval.)"}</pre>
            </div>
            <div>
              <h3>Proposed README.md</h3>
              <pre>{preview.documentation}</pre>
            </div>
          </div>

          <div className="repair-approval-controls">
            <h3>Approval Required</h3>
            <div className="button-row">
              <button type="button" className="approve-button" onClick={handleApply} disabled={applying}>
                {applying ? "Saving…" : "Approve & Save README.md"}
              </button>
              <button type="button" className="secondary-button" onClick={handleCancel} disabled={applying}>
                Cancel & Discard Preview
              </button>
            </div>
          </div>
        </section>
      )}

      {applyResult && (
        <section className="ai-result project-success">
          <h2>README.md Saved</h2>
          <p><strong>Backup location:</strong></p>
          <pre>{applyResult.backup_location}</pre>
          {!rollbackResult && (
            <button
              type="button"
              className="secondary-button"
              onClick={handleRollback}
              disabled={rollingBack}
            >
              {rollingBack ? "Rolling Back…" : "Rollback README.md Change"}
            </button>
          )}
        </section>
      )}
    </section>
  );
}
