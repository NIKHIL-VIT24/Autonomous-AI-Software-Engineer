export default function RepairVerificationCard({
  applyResult,
  rollbackResult,
  rollbackError,
  rollbackLoading,
  applyLoading,
  onRollback,
  onRunAgain,
  runLoading,
}) {
  if (!applyResult) return null;

  const verificationStatus = applyResult.verification?.status || "unavailable";
  const lifecycleLabel = rollbackResult
    ? "Rolled Back"
    : verificationStatus === "passed"
      ? "Applied & Verified (Passed)"
      : verificationStatus === "failed"
        ? "Applied — Verification Failed"
        : "Applied — Verification Unavailable";

  const lifecycleColor = rollbackResult
    ? "#f59e0b"
    : verificationStatus === "passed"
      ? "#22c55e"
      : verificationStatus === "failed"
        ? "#ef4444"
        : "#ff9a45";

  return (
    <section className="ai-result project-success" aria-label="Repair verification status">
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

      <p><strong>Repair ID:</strong> <code>{applyResult.repair_id}</code></p>
      <p><strong>Files modified:</strong> {applyResult.files_modified?.join(", ") || "None"}</p>
      <p><strong>Backup location:</strong></p>
      <pre>{applyResult.backup_location}</pre>
      <p>{applyResult.message}</p>

      <div className="card" style={{ marginTop: "16px" }}>
        <h3>Post-repair Verification</h3>
        {applyResult.verification ? (
          <>
            <p style={{ fontWeight: 700, color: lifecycleColor }}>
              Status: {verificationStatus}
            </p>
            <p>{applyResult.verification.message}</p>
            {applyResult.verification.return_code !== null && applyResult.verification.return_code !== undefined && (
              <p><strong>Pytest exit code:</strong> {applyResult.verification.return_code}</p>
            )}
            {applyResult.verification.timed_out && (
              <p className="error-message">Pytest reached the verification timeout.</p>
            )}
            {applyResult.verification.stdout && (
              <>
                <h4>Pytest output</h4>
                <pre>{applyResult.verification.stdout}</pre>
              </>
            )}
            {applyResult.verification.stderr && (
              <>
                <h4>Pytest errors / details</h4>
                <pre>{applyResult.verification.stderr}</pre>
              </>
            )}
          </>
        ) : (
          <p className="error-message">Verification details were not returned.</p>
        )}
      </div>

      {rollbackError && (
        <div className="error-message" role="alert" style={{ marginTop: "12px" }}>
          <strong>Rollback error:</strong> {rollbackError}
        </div>
      )}

      {rollbackResult && (
        <p className="approval-message" role="status" style={{ marginTop: "12px" }}>
          {rollbackResult.message} Backup retained at {rollbackResult.backup_location}.
        </p>
      )}

      <div className="button-row" style={{ marginTop: "16px" }}>
        {onRunAgain && (
          <button
            type="button"
            className="run-project-button"
            onClick={onRunAgain}
            disabled={runLoading || applyLoading}
          >
            {runLoading ? "Running Again…" : "▶ Run Again & Verify"}
          </button>
        )}
        {verificationStatus === "failed" && !rollbackResult && onRollback && (
          <button
            type="button"
            className="generate-project-button"
            onClick={onRollback}
            disabled={rollbackLoading || applyLoading}
          >
            {rollbackLoading ? "Rolling Back…" : "Rollback Changes"}
          </button>
        )}
      </div>
    </section>
  );
}
