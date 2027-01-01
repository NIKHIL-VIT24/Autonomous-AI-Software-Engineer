export default function CodeOptimization({
  selectedProject,
  projectFiles,
  filesLoading,
  optimizationLoading,
  optimizationApplying,
  optimizationCancelling,
  optimizationRollingBack,
  optimizationResult,
  optimizationError,
  optimizationNotice,
  optimizationApplyResult,
  optimizationRollbackResult,
  optimizationPreviewEntries,
  optimizationChangedCount,
  onOptimize,
  onApply,
  onCancel,
  onRollback,
  onRunProject,
  runLoading,
}) {
  const verification = optimizationApplyResult?.verification;
  const verificationStatus = verification?.status || "unavailable";
  const lifecycleLabel = optimizationRollbackResult
    ? "Rolled Back"
    : optimizationApplyResult
      ? verificationStatus === "passed"
        ? "Applied & Verified (Passed)"
        : verificationStatus === "failed"
          ? "Applied — Verification Failed"
          : "Applied — Verification Unavailable"
      : null;

  const lifecycleColor = optimizationRollbackResult
    ? "#f59e0b"
    : verificationStatus === "passed"
      ? "#22c55e"
      : verificationStatus === "failed"
        ? "#ef4444"
        : "#ff9a45";

  return (
    <section className="welcome">
      <h2>AI Code Optimization System</h2>

      <p>
        DevPilot AI analyzes your selected project and looks for meaningful improvements.
        It shows a preview first; your source files are not changed unless you approve the optimization.
      </p>

      <div className="task-form">
        <h3>Selected Project</h3>

        {selectedProject ? (
          <div className="ai-result">
            <p><strong>Project:</strong> {selectedProject.project_name}</p>
            <p><strong>Project ID:</strong> {selectedProject.project_id}</p>
            <p><strong>Files loaded:</strong> {projectFiles.length}</p>
          </div>
        ) : (
          <p className="error-message">
            No project selected. Return to Dashboard and select a project in Project Explorer first.
          </p>
        )}

        <div className="button-row">
          <button
            type="button"
            onClick={onOptimize}
            disabled={!selectedProject || optimizationLoading || optimizationApplying || filesLoading}
          >
            {optimizationLoading ? "Analyzing Code…" : "1. Analyze & Optimize Code"}
          </button>

          {optimizationLoading && (
            <button
              type="button"
              className="secondary-button"
              onClick={onCancel}
              disabled={optimizationCancelling}
            >
              Cancel Analysis
            </button>
          )}
        </div>

        <p className="run-security-note">
          Optimization is preview-only at first. Review the proposed code before approving any changes.
        </p>
      </div>

      {optimizationError && (
        <div className="error-message" role="alert">
          <strong>Optimization error:</strong> {optimizationError}
        </div>
      )}

      {optimizationNotice && (
        <p className="approval-message" role="status">{optimizationNotice}</p>
      )}

      {optimizationResult?.source_truncated && (
        <p className="run-security-note">
          Some large files were skipped due to size limits; only the displayed files were analyzed.
        </p>
      )}

      {optimizationResult?.status === "no_changes" && (
        <section className="ai-result">
          <h2>No Meaningful Optimizations Needed</h2>
          <p>{optimizationResult.message}</p>
          {optimizationResult.analysis && (
            <>
              <h3>AI Analysis</h3>
              <pre>{optimizationResult.analysis}</pre>
            </>
          )}
          <p className="approval-message">
            Your original project files have not been modified.
          </p>
        </section>
      )}

      {optimizationResult?.status === "preview_ready" && (
        <section className="ai-result">
          <h2>AI Optimization Preview Ready</h2>
          <p><strong>Project:</strong> {selectedProject?.project_name}</p>
          {optimizationResult.opt_id && (
            <p><strong>Optimization ID:</strong> <code>{optimizationResult.opt_id}</code></p>
          )}
          <p><strong>Files proposed for change:</strong> {optimizationChangedCount}</p>

          {optimizationResult.analysis && (
            <>
              <h3>Optimization Analysis</h3>
              <pre>{optimizationResult.analysis}</pre>
            </>
          )}

          {optimizationPreviewEntries.length > 0 ? (
            optimizationPreviewEntries.map((change, index) => {
              const originalFile = projectFiles.find((file) => file.file_path === change.path);
              const originalCode =
                change.original_code ??
                change.original_content ??
                originalFile?.content ??
                "Original source is not available in the current Project Explorer view.";
              const optimizedCode =
                change.optimized_code ??
                change.optimized_content ??
                change.proposed_content ??
                change.new_code ??
                "The API did not include optimized source for this file.";
              const metrics = change.metrics;

              return (
                <div className="repair-change" key={`${change.path}-${index}`}>
                  <h3>{change.path}</h3>
                  {change.reason && <p><strong>Reason:</strong> {change.reason}</p>}
                  {metrics && (
                    <p className="finding-meta">
                      <strong>Size:</strong> {metrics.original_bytes} B → {metrics.optimized_bytes} B (
                      {metrics.byte_delta >= 0 ? `+${metrics.byte_delta}` : metrics.byte_delta} B)
                      {" · "}
                      <strong>Lines:</strong> {metrics.original_lines} → {metrics.optimized_lines} (
                      {metrics.line_delta >= 0 ? `+${metrics.line_delta}` : metrics.line_delta})
                    </p>
                  )}
                  <div className="diff-grid">
                    <div>
                      <h4>Original Code</h4>
                      <pre>{originalCode}</pre>
                    </div>
                    <div>
                      <h4>Proposed Optimized Code</h4>
                      <pre>{optimizedCode}</pre>
                    </div>
                  </div>
                </div>
              );
            })
          ) : (
            <p>
              The optimization analysis completed, but no file-by-file preview was returned.
            </p>
          )}

          {optimizationChangedCount > 0 && optimizationPreviewEntries.length > 0 && !optimizationApplyResult && (
            <div className="repair-approval-controls">
              <h3>Approval Required</h3>
              <p>
                Review the proposed changes carefully. Approving creates a backup, verifies hashes,
                and runs existing tests when available. Cancelling discards the persisted preview.
              </p>
              <div className="button-row">
                <button
                  type="button"
                  className="approve-button"
                  onClick={onApply}
                  disabled={optimizationApplying || optimizationLoading || optimizationCancelling}
                >
                  {optimizationApplying ? "Applying & Verifying…" : "Approve & Apply Optimization"}
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={onCancel}
                  disabled={optimizationApplying || optimizationCancelling}
                >
                  {optimizationCancelling ? "Cancelling…" : "Cancel & Discard Preview"}
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {optimizationApplyResult && (
        <section className="ai-result project-success" aria-label="Optimization result and verification">
          <div className="findings-header">
            <h2>{lifecycleLabel}</h2>
            <span
              className="finding-badge"
              style={{
                color: lifecycleColor,
                border: `1px solid ${lifecycleColor}`,
                background: "rgba(15, 23, 42, 0.5)",
              }}
            >
              {lifecycleLabel}
            </span>
          </div>

          {optimizationApplyResult.opt_id && (
            <p><strong>Optimization ID:</strong> <code>{optimizationApplyResult.opt_id}</code></p>
          )}
          {optimizationApplyResult.files_modified && (
            <p>
              <strong>Files modified:</strong>{" "}
              {Array.isArray(optimizationApplyResult.files_modified)
                ? optimizationApplyResult.files_modified.join(", ")
                : optimizationApplyResult.files_modified}
            </p>
          )}
          {optimizationApplyResult.backup_location && (
            <>
              <p><strong>Backup location:</strong></p>
              <pre>{optimizationApplyResult.backup_location}</pre>
            </>
          )}
          <p>{optimizationApplyResult.message || "The approved optimization has been applied."}</p>

          {verification && (
            <div className="card" style={{ marginTop: "14px" }}>
              <h3>Post-Optimization Test Verification</h3>
              <p style={{ fontWeight: 700, color: lifecycleColor }}>
                Status: {verification.status}
              </p>
              <p>{verification.message}</p>
              {verification.return_code !== null && verification.return_code !== undefined && (
                <p><strong>Pytest exit code:</strong> {verification.return_code}</p>
              )}
              {verification.isolation_warning && (
                <p className="run-security-note">{verification.isolation_warning}</p>
              )}
              {verification.stdout && (
                <>
                  <h4>Pytest output</h4>
                  <pre>{verification.stdout}</pre>
                </>
              )}
              {verification.stderr && (
                <>
                  <h4>Pytest errors / details</h4>
                  <pre>{verification.stderr}</pre>
                </>
              )}
            </div>
          )}

          {optimizationRollbackResult && (
            <p className="approval-message" role="status" style={{ marginTop: "12px" }}>
              {optimizationRollbackResult.message} Restored:{" "}
              {(optimizationRollbackResult.restored_files || []).join(", ")}.
            </p>
          )}

          <div className="button-row" style={{ marginTop: "14px" }}>
            <button
              type="button"
              className="run-project-button"
              onClick={onRunProject}
              disabled={runLoading || optimizationApplying}
            >
              {runLoading ? "Running Project…" : "▶ Run Project to Verify"}
            </button>
            {optimizationApplyResult.opt_id && !optimizationRollbackResult && onRollback && (
              <button
                type="button"
                className="secondary-button"
                onClick={onRollback}
                disabled={optimizationRollingBack || optimizationApplying}
              >
                {optimizationRollingBack ? "Rolling Back…" : "Rollback Optimization"}
              </button>
            )}
          </div>
        </section>
      )}
    </section>
  );
}
