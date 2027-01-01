import { useCallback, useEffect, useState } from "react";
import { API_URL, apiJson } from "../../services/api";

export default function SettingsPage({ backendStatus, githubAuth, onDisconnectGithub }) {
  const [aiStatus, setAiStatus] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadAiStatus = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiJson("/ai/status", { cache: "no-store" });
      setAiStatus(data);
    } catch (err) {
      setError(err.message || "Could not fetch AI configuration status.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    apiJson("/ai/status", { cache: "no-store" })
      .then((data) => {
        if (!cancelled) {
          setAiStatus(data);
          setError("");
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err.message || "Could not fetch AI configuration status.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <>
      <section className="welcome">
        <div className="explorer-header">
          <div>
            <h2>AI Provider Configuration (Read-Only)</h2>
            <p>
              Loaded from the backend <code>GET /ai/status</code> endpoint. Secrets are never exposed.
              To change these values, update your local <code>.env</code> file and restart the backend.
            </p>
          </div>
          <button type="button" className="secondary-button" onClick={loadAiStatus} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh Status"}
          </button>
        </div>

        {error && (
          <div className="error-message" role="alert">
            <strong>Status error:</strong> {error}
          </div>
        )}

        {aiStatus && (
          <div className="cards">
            <div className="card">
              <h3>Provider</h3>
              <h2>{aiStatus.provider}</h2>
              <p>{aiStatus.configured ? "API key configured" : "API key missing (GitHub-only mode)"}</p>
            </div>
            <div className="card">
              <h3>Active Model</h3>
              <h2 style={{ fontSize: "20px", wordBreak: "break-word" }}>{aiStatus.model}</h2>
              <p>Controlled via <code>GEMINI_MODEL</code></p>
            </div>
            <div className="card">
              <h3>Timeout / Retries</h3>
              <h2>{Math.round((aiStatus.timeout_ms || 0) / 1000)}s / {aiStatus.retry_attempts}</h2>
              <p>HTTP retry policy</p>
            </div>
          </div>
        )}
      </section>

      <section className="welcome">
        <h2>Backend & GitHub Connection</h2>
        <div className="cards">
          <div className="card">
            <h3>Backend API</h3>
            <h2>{backendStatus}</h2>
            <p><code>{API_URL}</code></p>
          </div>
          <div className="card">
            <h3>GitHub OAuth</h3>
            <h2>{githubAuth.connected ? "Connected" : "Disconnected"}</h2>
            <p>{githubAuth.connected ? `Account: ${githubAuth.user?.login}` : "Configure GitHub App env vars to enable live OAuth."}</p>
          </div>
        </div>

        {githubAuth.connected && (
          <button type="button" className="secondary-button" onClick={onDisconnectGithub}>
            Disconnect GitHub Account
          </button>
        )}
      </section>

      <section className="welcome">
        <h2>Runtime Security Notice</h2>
        <p>
          Generated Python projects and unit tests execute using a stripped environment allowlist
          (<code>safe_subprocess_env</code>) that blocks secret leakage (<code>GEMINI_API_KEY</code>,
          GitHub secrets, encryption keys). Containerized Docker sandboxing and persistent user-configurable
          settings endpoints are scheduled for later phases.
        </p>
      </section>
    </>
  );
}
