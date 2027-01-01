export default function RepairPreviewNotices({ preview }) {
  if (!preview) return null;

  const protectedIssues = preview.protected_test_issues || [];
  const rejectedChanges = preview.rejected_changes || [];
  const seen = new Set();
  const combinedProtected = [];

  for (const item of [...protectedIssues, ...rejectedChanges]) {
    if (!item?.path || seen.has(item.path)) continue;
    seen.add(item.path);
    combinedProtected.push(item);
  }

  const isNoEligible = preview.status === "no_eligible_repair_targets";
  const isReady = preview.status === "preview_ready" && preview.files_changed > 0;
  const isNoChanges =
    preview.status === "preview_ready" &&
    preview.files_changed === 0 &&
    combinedProtected.length === 0;

  return (
    <>
      {isReady && (
        <p className="approval-message" role="status">
          <strong>Repair preview ready.</strong> Review and approve before applying. No project files have been modified yet.
        </p>
      )}

      {isNoEligible && (
        <div className="error-message" role="status">
          <strong>No eligible repair targets (manual fix required):</strong>{" "}
          {preview.message ||
            "All detected issues concern protected test files that AI repairs cannot modify."}
        </div>
      )}

      {combinedProtected.length > 0 && (
        <div className="error-message" role="alert">
          <strong>Protected test-file issue (manual correction required):</strong>
          <p>
            DevPilot AI does not modify existing test files. Fix the following file(s) manually and re-run the project:
          </p>
          <ul>
            {combinedProtected.map((item, idx) => (
              <li key={`${item.path}-${idx}`}>
                <code>{item.path}</code>
                {item.line ? ` (line ${item.line})` : ""} — {item.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {isNoChanges && (
        <p className="approval-message" role="status">
          <strong>AI returned no changes.</strong> No modifications were proposed for eligible application code, and no files were changed.
        </p>
      )}
    </>
  );
}
