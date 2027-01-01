import { useMemo, useState } from "react";

const SEVERITY_ORDER = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
  informational: 4,
};

const SEVERITY_COLORS = {
  critical: { color: "#fecaca", bg: "rgba(220, 38, 38, 0.2)", border: "#dc2626" },
  high: { color: "#fed7aa", bg: "rgba(234, 88, 12, 0.2)", border: "#ea580c" },
  medium: { color: "#fde68a", bg: "rgba(202, 138, 4, 0.2)", border: "#ca8a04" },
  low: { color: "#bfdbfe", bg: "rgba(37, 99, 235, 0.2)", border: "#2563eb" },
  informational: { color: "#cbd5e1", bg: "rgba(100, 116, 139, 0.2)", border: "#64748b" },
};

export default function FindingsPanel({
  title = "Unified Findings",
  findings = [],
  loading = false,
  error = "",
  emptyMessage = "No canonical findings were reported for this check.",
}) {
  const [severityFilter, setSeverityFilter] = useState("all");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");

  const sources = useMemo(() => {
    const set = new Set();
    findings.forEach((item) => {
      if (item?.source) set.add(item.source);
    });
    return Array.from(set).sort();
  }, [findings]);

  const filtered = useMemo(() => {
    return findings
      .filter((item) => {
        if (!item) return false;
        const severity = String(item.severity || "").toLowerCase();
        const status = String(item.status || "").toLowerCase();
        if (severityFilter !== "all" && severity !== severityFilter) return false;
        if (sourceFilter !== "all" && item.source !== sourceFilter) return false;
        if (statusFilter !== "all" && status !== statusFilter) return false;
        return true;
      })
      .sort((a, b) => {
        const aRank = SEVERITY_ORDER[String(a.severity || "").toLowerCase()] ?? 99;
        const bRank = SEVERITY_ORDER[String(b.severity || "").toLowerCase()] ?? 99;
        return aRank - bRank;
      });
  }, [findings, severityFilter, sourceFilter, statusFilter]);

  return (
    <section className="ai-result findings-panel" aria-label={title}>
      <div className="findings-header">
        <div>
          <h3>{title}</h3>
          <p className="findings-subtitle">
            Showing {filtered.length} of {findings.length} canonical findings
          </p>
        </div>

        <div className="findings-filters">
          <label>
            Severity
            <select value={severityFilter} onChange={(e) => setSeverityFilter(e.target.value)}>
              <option value="all">All</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
              <option value="informational">Informational</option>
            </select>
          </label>

          <label>
            Source
            <select value={sourceFilter} onChange={(e) => setSourceFilter(e.target.value)}>
              <option value="all">All</option>
              {sources.map((source) => (
                <option key={source} value={source}>
                  {source}
                </option>
              ))}
            </select>
          </label>

          <label>
            Status
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="all">All</option>
              <option value="confirmed">Confirmed</option>
              <option value="unconfirmed">Unconfirmed</option>
              <option value="informational">Informational</option>
            </select>
          </label>
        </div>
      </div>

      {loading && <p role="status">Loading findings…</p>}

      {!loading && error && (
        <div className="error-message" role="alert">
          <strong>Findings error:</strong> {error}
        </div>
      )}

      {!loading && !error && findings.length === 0 && (
        <p className="findings-empty">{emptyMessage}</p>
      )}

      {!loading && !error && findings.length > 0 && filtered.length === 0 && (
        <p className="findings-empty">No findings match the active filters.</p>
      )}

      {!loading && !error && filtered.length > 0 && (
        <div className="findings-list">
          {filtered.map((finding, index) => {
            const sev = String(finding.severity || "informational").toLowerCase();
            const badgeStyle = SEVERITY_COLORS[sev] || SEVERITY_COLORS.informational;
            const evidenceItems = Array.isArray(finding.evidence)
              ? finding.evidence
              : finding.evidence
                ? [finding.evidence]
                : [];
            const location = finding.file_path
              ? `${finding.file_path}${finding.line_number ? `:${finding.line_number}` : ""}`
              : finding.package_name
                ? `package: ${finding.package_name}`
                : finding.location || null;

            return (
              <article
                key={finding.finding_id || `${finding.source}-${index}`}
                className="finding-card"
                style={{ borderLeft: `4px solid ${badgeStyle.border}` }}
              >
                <div className="finding-card-top">
                  <h4>{finding.title || "Untitled finding"}</h4>
                  <div className="finding-badges">
                    <span
                      className="finding-badge"
                      style={{
                        color: badgeStyle.color,
                        background: badgeStyle.bg,
                        border: `1px solid ${badgeStyle.border}`,
                      }}
                    >
                      {sev}
                    </span>
                    <span className="finding-badge neutral">{finding.status || "unconfirmed"}</span>
                  </div>
                </div>

                <p className="finding-meta">
                  <strong>Source:</strong> {finding.source || "Unknown"}
                  {Array.isArray(finding.contributing_checks) && finding.contributing_checks.length > 1 && (
                    <> · <strong>Checks:</strong> {finding.contributing_checks.join(", ")}</>
                  )}
                  {location && (
                    <> · <strong>Location:</strong> <code>{location}</code></>
                  )}
                </p>

                {finding.description && <p>{finding.description}</p>}

                {evidenceItems.length > 0 && (
                  <details className="finding-evidence">
                    <summary>Evidence ({evidenceItems.length})</summary>
                    <pre>
                      {evidenceItems
                        .map((item) => (typeof item === "string" ? item : JSON.stringify(item, null, 2)))
                        .join("\n---\n")}
                    </pre>
                  </details>
                )}

                {finding.recommendation && (
                  <p className="finding-recommendation">
                    <strong>Recommendation:</strong> {finding.recommendation}
                  </p>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
