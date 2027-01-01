import RepositoryAnalysisPanel from "../github/RepositoryAnalysisPanel";
import GitHubWorkflowPanel from "../github/GitHubWorkflowPanel";

export default function RepositoriesPage({
  projects,
  projectsLoading,
  projectsError,
  selectedProject,
  onRefreshProjects,
  onOpenProject,
  onNavigate,
  githubAuth,
  githubRepositories,
  githubRepositoriesLoading,
  githubRepositoriesError,
  githubSelection,
  githubSelectionSaving,
  onRefreshGithubRepos,
  onSelectGithubRepo,
  onClearGithubSelection,
}) {
  return (
    <>
      <section className="welcome">
        <div className="explorer-header">
          <div>
            <h2>Local Generated Projects</h2>
            <p>Select a local generated project to open in Explorer, Health, Repair, Testing, or Documentation.</p>
          </div>
          <button type="button" onClick={onRefreshProjects} disabled={projectsLoading}>
            {projectsLoading ? "Refreshing…" : "Refresh Projects"}
          </button>
        </div>

        {projectsError && (
          <div className="error-message" role="alert">
            <strong>Error:</strong> {projectsError}
          </div>
        )}

        {projects.length === 0 && !projectsLoading && (
          <p className="findings-empty">No generated projects found yet. Create one from the Dashboard.</p>
        )}

        {projects.length > 0 && (
          <ul className="github-repository-list">
            {projects.map((project) => {
              const isSelected = selectedProject?.project_id === project.project_id;
              return (
                <li key={`${project.project_name}-${project.project_id}`} className="github-repository-item">
                  <div className="github-repository-details">
                    <strong>{project.project_name}</strong>
                    <div className="github-repository-meta">
                      <span>ID: <code>{project.project_id}</code></span>
                      <span>{project.files_count} files</span>
                    </div>
                  </div>
                  <div className="button-row">
                    <button
                      type="button"
                      className={isSelected ? "approve-button" : ""}
                      onClick={() => onOpenProject(project)}
                    >
                      {isSelected ? "Selected" : "Select"}
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => {
                        onOpenProject(project);
                        onNavigate("project_health");
                      }}
                    >
                      Health
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => {
                        onOpenProject(project);
                        onNavigate("documentation");
                      }}
                    >
                      Docs
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="welcome">
        <div className="explorer-header">
          <div>
            <h2>Connected GitHub Repositories</h2>
            <p>
              {githubAuth.connected
                ? `Connected as ${githubAuth.user?.login}. Select a repository to run read-only analysis or browse issues.`
                : "Connect GitHub from the Dashboard to browse and analyze remote repositories."}
            </p>
          </div>
          {githubAuth.connected && (
            <button type="button" className="secondary-button" onClick={onRefreshGithubRepos} disabled={githubRepositoriesLoading}>
              {githubRepositoriesLoading ? "Refreshing…" : "Refresh GitHub List"}
            </button>
          )}
        </div>

        {githubAuth.connected && githubSelection && (
          <div className="github-selected-repository">
            <p><strong>Selected:</strong> {githubSelection.full_repository_name}</p>
            <button type="button" className="secondary-button" onClick={onClearGithubSelection}>
              Clear selection
            </button>
          </div>
        )}

        {githubRepositoriesError && (
          <div className="error-message" role="alert">{githubRepositoriesError}</div>
        )}

        {githubAuth.connected && githubRepositories.length > 0 && (
          <ul className="github-repository-list">
            {githubRepositories.map((repo) => {
              const isSelected = githubSelection?.repository_id === repo.id;
              return (
                <li key={repo.id} className="github-repository-item">
                  <div className="github-repository-details">
                    <strong>{repo.full_name}</strong>
                    <div className="github-repository-meta">
                      <span>{repo.private ? "Private" : "Public"}</span>
                      <span>Branch: {repo.default_branch || "Not set"}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={githubSelectionSaving || isSelected || !githubAuth.csrfToken}
                    onClick={() => onSelectGithubRepo(repo)}
                  >
                    {isSelected ? "Selected" : "Select repository"}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <RepositoryAnalysisPanel githubAuth={githubAuth} githubSelection={githubSelection} />
      <GitHubWorkflowPanel githubAuth={githubAuth} githubSelection={githubSelection} />
    </>
  );
}
