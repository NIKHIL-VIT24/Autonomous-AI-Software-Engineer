
import { useEffect, useState } from "react";
import "./App.css";

function App() {
  const [backendStatus, setBackendStatus] = useState("Checking...");
  const [message, setMessage] = useState("");

  useEffect(() => {
    fetch("http://127.0.0.1:8000/health")
      .then((response) => {
        if (!response.ok) {
          throw new Error("Backend request failed");
        }

        return response.json();
      })
      .then((data) => {
        setBackendStatus(data.status);
        setMessage("Backend connection successful");
      })
      .catch(() => {
        setBackendStatus("Offline");
        setMessage("Could not connect to backend");
      });
  }, []);

  return (
    <div className="app">
      <aside className="sidebar">
        <h2>DevPilot AI</h2>
        <p className="subtitle">AI Software Engineer</p>

        <nav>
          <p className="active">Dashboard</p>
          <p>Repositories</p>
          <p>Tasks</p>
          <p>Code Reviews</p>
          <p>Settings</p>
        </nav>
      </aside>

      <main className="main">
        <header>
          <h1>Dashboard</h1>
          <p>Welcome to your AI software engineering workspace.</p>
        </header>

        <section className="cards">
          <div className="card">
            <h3>Repositories</h3>
            <h2>0</h2>
            <p>Connected repositories</p>
          </div>

          <div className="card">
            <h3>Active Tasks</h3>
            <h2>0</h2>
            <p>Currently running tasks</p>
          </div>

          <div className="card">
            <h3>Backend Status</h3>
            <h2 className={backendStatus === "healthy" ? "healthy" : ""}>
              {backendStatus}
            </h2>
            <p>{message}</p>
          </div>
        </section>

        <section className="welcome">
          <h2>Your AI engineering workspace</h2>

          <p>
            Connect a repository, submit a coding issue, and let your AI
            software engineer help analyze and solve it.
          </p>

          <button disabled>
            Connect Repository — Coming Soon
          </button>
        </section>
      </main>
    </div>
  );
}

export default App;
