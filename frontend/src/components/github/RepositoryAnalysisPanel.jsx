import { useState } from "react";
import { apiJson } from "../../services/api";

export default function RepositoryAnalysisPanel({ githubAuth, githubSelection }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [overview, setOverview] = useState(null);
  const [technology, setTechnology] = useState(null);
  const [structure, setStructure] = useState(null);
  const [metadata, setMetadata] = useState(null);

  const runAnalysis = async (kind) => {
    if (!githubAuth.connected || !githubSelection) return;
    setLoading(true);
    setError("");
    try {
      const fetchOpts = { credentials: "include", cache: "no-store" };
      if (kind === "all") {
        const [metaData, techData, overviewData] = await Promise.all([
          apiJson("/auth/github/repository-analysis/metadata", fetchOpts),
          apiJson("/auth/github/repository-analysis/technology", fetchOpts),
          apiJson("/auth/github/repository-analysis/overview", fetchOpts),
        ]);
        setMetadata(metaData);
        setTechnology(techData);
        setOverview(overviewData);
      } else if (kind === "structure") {
        const data = await apiJson("/auth/github/repository-analysis/structure", fetchOpts);
        setStructure(data);
      }
    } catch (err) {
      setError(err.message || "Could not analyze the selected GitHub repository.");
    } finally {
      setLoading(false);
    }
  };

  if (!githubAuth.connected) {
    return (
      <section className="welcome">
        <h2>GitHub Repository Analysis</h2>
        <p>Connect your GitHub account to analyze accessible repositories.</p>
      </section>
    );
  }

  if (!githubSelection) {
    return (
      <section className="welcome">
        <h2>GitHub Repository Analysis</h2>
        <p>Select a GitHub repository first to inspect its metadata, structure, languages, and frameworks.</p>
      </section>
    );
  }

  return (
    <section className="welcome" aria-labelledby="repo-analysis-title">
      <div className="explorer-header">
        <div>
          <h2 id="repo-analysis-title">Repository Analysis: {githubSelection.full_repository_name}</h2>
          <p>Read-only, bounded GitHub API analysis scoped to your authenticated session.</p>
        </div>
        <div className="button-row">
          <button type="button" onClick={() => runAnalysis("all")} disabled={loading}>
            {loading ? "Analyzing…" : "Run Overview & Tech Analysis"}
          </button>
          <button type="button" className="secondary-button" onClick={() => runAnalysis("structure")} disabled={loading}>
            {loading ? "Loading…" : "Load File Structure"}
          </button>
        </div>
      </div>

      {error && (
        <div className="error-message" role="alert">
          <strong>Analysis error:</strong> {error}
        </div>
      )}

      {!loading && !error && !overview && !technology && !metadata && !structure && (
        <p className="findings-empty">
          No analysis loaded yet. Run the overview or structure scan above.
        </p>
      )}

      {(metadata || overview) && (
        <div className="cards" style={{ marginTop: "16px" }}>
          <div className="card">
            <h3>Default Branch</h3>
            <h2>{metadata?.default_branch || overview?.repository?.default_branch || "N/A"}</h2>
            <p>{(metadata?.private ?? overview?.repository?.private) ? "Private" : "Public"} repository</p>
          </div>
          <div className="card">
            <h3>Files / Directories</h3>
            <h2>
              {overview?.structure?.file_count ?? structure?.counts?.files ?? 0} /{" "}
              {overview?.structure?.directory_count ?? structure?.counts?.directories ?? 0}
            </h2>
            <p>Commit: <code>{(overview?.analyzed_commit_sha || structure?.commit_sha || "").slice(0, 10) || "N/A"}</code></p>
          </div>
          <div className="card">
            <h3>Frameworks Detected</h3>
            <h2>{overview?.frameworks?.length ?? technology?.frameworks?.length ?? 0}</h2>
            <p>{(overview?.ecosystems || technology?.ecosystems || []).filter((e) => e.detected).map((e) => e.name).join(", ") || "None detected"}</p>
          </div>
        </div>
      )}

      {technology && (
        <div className="ai-result">
          <h3>Technology Stack</h3>
          <p>
            <strong>Languages:</strong>{" "}
            {technology.languages?.length
              ? technology.languages.map((lang) => `${lang.name} (${lang.bytes} B)`).join(", ")
              : "None reported"}
          </p>
          <p>
            <strong>Frameworks:</strong>{" "}
            {technology.frameworks?.length
              ? technology.frameworks.map((fw) => `${fw.name} [${fw.ecosystem}]`).join(", ")
              : "None detected"}
          </p>
          <p>
            <strong>Dependency Manifests:</strong>{" "}
            {technology.dependency_files?.length ? technology.dependency_files.join(", ") : "None found"}
          </p>
          <p>
            <strong>Config Files:</strong>{" "}
            {technology.configuration_files?.length ? technology.configuration_files.join(", ") : "None found"}
          </p>
        </div>
      )}

      {overview?.structure && (
        <div className="ai-result">
          <h3>Overview Summary</h3>
          <p>
            <strong>Top-level directories:</strong>{" "}
            {overview.structure.top_level_directories?.length
              ? overview.structure.top_level_directories.join(", ")
              : "None"}
          </p>
          <p>
            <strong>File extensions:</strong>{" "}
            {overview.structure.file_extensions?.length
              ? overview.structure.file_extensions.map((ext) => `${ext.extension} (${ext.count})`).join(", ")
              : "None"}
          </p>
        </div>
      )}

      {structure && (
        <details className="ai-result" open>
          <summary style={{ cursor: "pointer", fontWeight: 700 }}>
            Repository Entries ({structure.entry_count})
          </summary>
          <pre style={{ maxHeight: "340px", overflowY: "auto" }}>
            {(structure.entries || []).slice(0, 300).map((e) => `${e.type.padEnd(6)} ${e.path}`).join("\n")}
            {structure.entries?.length > 300 ? `\n... (${structure.entries.length - 300} more entries truncated in preview)` : ""}
          </pre>
        </details>
      )}
    </section>
  );
}
