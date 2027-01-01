
import { useEffect, useState } from "react";
import "./App.css";

const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

function App() {
  const [backendStatus, setBackendStatus] = useState("Checking...");
  const [message, setMessage] = useState("");

  const [task, setTask] = useState("");
  const [plan, setPlan] = useState("");
  const [approved, setApproved] = useState(false);
  const [aiResponse, setAiResponse] = useState("");

  const [planning, setPlanning] = useState(false);
  const [loading, setLoading] = useState(false);
  const [taskError, setTaskError] = useState("");
  const [completedTasks, setCompletedTasks] = useState(0);
  const [githubAuth, setGithubAuth] = useState({ loading: true, connected: false, user: null, csrfToken: "", error: "", notice: "" });
  const [githubDisconnecting, setGithubDisconnecting] = useState(false);
  const [githubRepositories, setGithubRepositories] = useState([]);
  const [githubRepositoriesLoading, setGithubRepositoriesLoading] = useState(false);
  const [githubRepositoriesError, setGithubRepositoriesError] = useState("");
  const [githubRepositoryPage, setGithubRepositoryPage] = useState(1);
  const [githubRepositoriesHasNext, setGithubRepositoriesHasNext] = useState(false);
  const [githubSelection, setGithubSelection] = useState(null);
  const [githubSelectionLoading, setGithubSelectionLoading] = useState(false);
  const [githubSelectionError, setGithubSelectionError] = useState("");
  const [githubSelectionNotice, setGithubSelectionNotice] = useState("");
  const [githubSelectionSaving, setGithubSelectionSaving] = useState(false);
  const [githubSelectionClearing, setGithubSelectionClearing] = useState(false);
  const [githubIssues, setGithubIssues] = useState([]);
  const [githubIssuesBrowsed, setGithubIssuesBrowsed] = useState(false);
  const [githubIssuesLoading, setGithubIssuesLoading] = useState(false);
  const [githubIssuesError, setGithubIssuesError] = useState("");
  const [githubIssuePage, setGithubIssuePage] = useState(1);
  const [githubIssuesHasNext, setGithubIssuesHasNext] = useState(false);
  const [githubIssueDetails, setGithubIssueDetails] = useState(null);
  const [githubIssueDetailsLoading, setGithubIssueDetailsLoading] = useState(false);
  const [githubIssuePlan, setGithubIssuePlan] = useState(null);
  const [githubIssuePlanLoading, setGithubIssuePlanLoading] = useState(false);
  const [githubIssuePlanError, setGithubIssuePlanError] = useState("");
  const [githubCodePaths, setGithubCodePaths] = useState([]);
  const [githubCreatePathText, setGithubCreatePathText] = useState("");
  const [githubCodeChanges, setGithubCodeChanges] = useState(null);
  const [githubCodeLoading, setGithubCodeLoading] = useState(false);

  // Project generation
  const [projectGenerating, setProjectGenerating] = useState(false);
  const [generatedProject, setGeneratedProject] = useState(null);

  // Project Explorer
  const [projects, setProjects] = useState([]);
  const [projectsLoading, setProjectsLoading] = useState(false);
  const [projectsError, setProjectsError] = useState("");

  const [selectedProject, setSelectedProject] = useState(null);
  const [projectFiles, setProjectFiles] = useState([]);
  const [filesLoading, setFilesLoading] = useState(false);
  const [filesError, setFilesError] = useState("");
  const [selectedFile, setSelectedFile] = useState(null);

  // Project execution
  const [runLoading, setRunLoading] = useState(false);
  const [runResult, setRunResult] = useState(null);
  const [runError, setRunError] = useState("");
  const [runInput, setRunInput] = useState("");

  // AI Debugger
  const [debugLoading, setDebugLoading] = useState(false);
  const [debugResult, setDebugResult] = useState("");
  const [debugError, setDebugError] = useState("");

  // Autonomous AI Repair
  const [repairLoading, setRepairLoading] = useState(false);
  const [repairPreview, setRepairPreview] = useState(null);
  const [repairError, setRepairError] = useState("");
  const [applyLoading, setApplyLoading] = useState(false);
  const [repairApplied, setRepairApplied] = useState(false);
  const [applyResult, setApplyResult] = useState(null);
  const [rollbackLoading, setRollbackLoading] = useState(false);
  const [rollbackError, setRollbackError] = useState("");
  const [rollbackResult, setRollbackResult] = useState(null);

  // AI Code Review
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewResult, setReviewResult] = useState(null);
  const [reviewError, setReviewError] = useState("");
  const [showCodeReview, setShowCodeReview] = useState(false);

  // AI Unit Testing
  const [showUnitTesting, setShowUnitTesting] = useState(false);
  const [testGenerating, setTestGenerating] = useState(false);
  const [testRunning, setTestRunning] = useState(false);
  const [testGenerationResult, setTestGenerationResult] = useState(null);
  const [testRunResult, setTestRunResult] = useState(null);
  const [testError, setTestError] = useState("");

  // AI Code Optimization
  const [showCodeOptimization, setShowCodeOptimization] = useState(false);
  const [optimizationLoading, setOptimizationLoading] = useState(false);
  const [optimizationApplying, setOptimizationApplying] = useState(false);
  const [optimizationResult, setOptimizationResult] = useState(null);
  const [optimizationError, setOptimizationError] = useState("");
  const [optimizationApplyResult, setOptimizationApplyResult] = useState(null);

    // AI Security Scanner
  const [showSecurityScanner, setShowSecurityScanner] = useState(false);
  const [securityScanLoading, setSecurityScanLoading] = useState(false);
  const [securityScanResult, setSecurityScanResult] = useState(null);
  const [securityScanError, setSecurityScanError] = useState("");


  // AI Dependency Analyzer
  const [showDependencyAnalyzer, setShowDependencyAnalyzer] = useState(false);
  const [dependencyLoading, setDependencyLoading] = useState(false);
  const [dependencyResult, setDependencyResult] = useState(null);
  const [dependencyError, setDependencyError] = useState("");

  // AI Project Health Dashboard
  const [showProjectHealth, setShowProjectHealth] = useState(false);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthResult, setHealthResult] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [showAutoBugFix, setShowAutoBugFix] = useState(false);


  // Load projects
  const loadProjects = async () => {
    setProjectsLoading(true);
    setProjectsError("");

    try {
      const response = await fetch(`${API_URL}/projects`);
      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not load projects.");
      }

      setProjects(data.projects || []);
    } catch (error) {
      setProjectsError(error.message || "Failed to load projects.");
    } finally {
      setProjectsLoading(false);
    }
  };

  const loadGithubRepositories = async (page = 1) => {
    setGithubRepositoriesLoading(true);
    setGithubRepositoriesError("");
    try {
      const response = await fetch(
        `${API_URL}/auth/github/repositories?page=${page}&per_page=50`,
        { credentials: "include" },
      );
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not load GitHub repositories.");
      }
      if (!Array.isArray(data.repositories)) {
        throw new Error("The GitHub repository response was invalid.");
      }
      setGithubRepositories(data.repositories);
      setGithubRepositoryPage(data.page || page);
      setGithubRepositoriesHasNext(Boolean(data.has_next_page));
    } catch (error) {
      setGithubRepositories([]);
      setGithubRepositoriesHasNext(false);
      setGithubRepositoriesError(error.message || "Could not load GitHub repositories.");
    } finally {
      setGithubRepositoriesLoading(false);
    }
  };

  const loadGithubSelection = async () => {
    setGithubSelectionLoading(true);
    setGithubSelectionError("");
    try {
      const response = await fetch(`${API_URL}/auth/github/selected-repository`, {
        credentials: "include",
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not load the saved repository.");
      }
      setGithubSelection(data || null);
    } catch (error) {
      setGithubSelectionError(error.message || "Could not load the saved repository.");
    } finally {
      setGithubSelectionLoading(false);
    }
  };

  const loadGithubAuthStatus = async () => {
    try {
      const response = await fetch(`${API_URL}/auth/github/status`, {
        credentials: "include",
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "GitHub authentication status is unavailable.");
      }
      setGithubAuth({
        loading: false,
        connected: Boolean(data.connected),
        user: data.user || null,
        csrfToken: data.csrf_token || "",
        error: "",
        notice: "",
      });
      if (data.connected) {
        await Promise.all([loadGithubRepositories(1), loadGithubSelection()]);
      } else {
        setGithubRepositories([]);
        setGithubRepositoriesHasNext(false);
        setGithubSelection(null);
        setGithubIssues([]);
        setGithubIssuesBrowsed(false);
        setGithubIssueDetails(null);
        setGithubIssuePlan(null);
        setGithubSelectionError("");
        setGithubSelectionNotice("");
      }
    } catch (error) {
      setGithubAuth({ loading: false, connected: false, user: null, csrfToken: "", error: error.message || "GitHub authentication is unavailable.", notice: "" });
      setGithubRepositories([]);
      setGithubRepositoriesHasNext(false);
      setGithubSelection(null);
      setGithubIssues([]);
      setGithubIssuesBrowsed(false);
      setGithubIssueDetails(null);
      setGithubIssuePlan(null);
    }
  };

  const saveGithubSelection = async (repository) => {
    setGithubSelectionSaving(true);
    setGithubSelectionError("");
    setGithubSelectionNotice("");
    try {
      const response = await fetch(`${API_URL}/auth/github/selected-repository`, {
        method: "PUT",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": githubAuth.csrfToken,
        },
        // The browser supplies the Origin header automatically; scripts cannot set it.
        body: JSON.stringify({ repository_id: repository.id }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not select this GitHub repository.");
      }
      setGithubSelection(data);
      setGithubIssues([]);
      setGithubIssuesBrowsed(false);
      setGithubIssueDetails(null);
      setGithubIssuePlan(null);
      setGithubSelectionNotice(`Selected ${data.full_repository_name}.`);
    } catch (error) {
      setGithubSelectionError(error.message || "Could not select this GitHub repository.");
    } finally {
      setGithubSelectionSaving(false);
    }
  };

  const clearGithubSelection = async () => {
    setGithubSelectionClearing(true);
    setGithubSelectionError("");
    setGithubSelectionNotice("");
    try {
      const response = await fetch(`${API_URL}/auth/github/selected-repository`, {
        method: "DELETE",
        credentials: "include",
        headers: { "X-CSRF-Token": githubAuth.csrfToken },
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not clear the selected repository.");
      }
      setGithubSelection(null);
      setGithubIssues([]);
      setGithubIssuesBrowsed(false);
      setGithubIssueDetails(null);
      setGithubIssuePlan(null);
      setGithubSelectionNotice("GitHub repository selection cleared.");
    } catch (error) {
      setGithubSelectionError(error.message || "Could not clear the selected repository.");
    } finally {
      setGithubSelectionClearing(false);
    }
  };

  const loadGithubIssues = async (page = 1) => {
    setGithubIssuesBrowsed(true);
    setGithubIssuesLoading(true);
    setGithubIssuesError("");
    setGithubIssueDetails(null);
    setGithubIssuePlan(null);
    setGithubCodeChanges(null);
    setGithubCodePaths([]);
    setGithubCreatePathText("");
    try {
      const response = await fetch(`${API_URL}/auth/github/issues?page=${page}&per_page=20`, {
        credentials: "include",
        cache: "no-store",
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not load repository issues.");
      if (!Array.isArray(data.issues)) throw new Error("The GitHub issue response was invalid.");
      setGithubIssues(data.issues);
      setGithubIssuePage(data.page || page);
      setGithubIssuesHasNext(Boolean(data.has_next_page));
    } catch (error) {
      setGithubIssues([]);
      setGithubIssuesHasNext(false);
      setGithubIssuesError(error.message || "Could not load repository issues.");
    } finally {
      setGithubIssuesLoading(false);
    }
  };

  const loadGithubIssueDetails = async (issueNumber) => {
    setGithubIssueDetailsLoading(true);
    setGithubIssuesError("");
    setGithubIssuePlan(null);
    setGithubCodeChanges(null);
    setGithubCodePaths([]);
    setGithubCreatePathText("");
    try {
      const response = await fetch(`${API_URL}/auth/github/issues/${issueNumber}`, {
        credentials: "include",
        cache: "no-store",
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not load this issue.");
      setGithubIssueDetails(data);
    } catch (error) {
      setGithubIssueDetails(null);
      setGithubIssuesError(error.message || "Could not load this issue.");
    } finally {
      setGithubIssueDetailsLoading(false);
    }
  };

  const analyzeGithubIssue = async () => {
    if (!githubIssueDetails || !githubAuth.csrfToken) return;
    setGithubIssuePlanLoading(true);
    setGithubIssuePlanError("");
    try {
      const response = await fetch(`${API_URL}/auth/github/issue-plans`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": githubAuth.csrfToken },
        body: JSON.stringify({ issue_number: githubIssueDetails.issue_number }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not create an implementation plan.");
      setGithubIssuePlan(data);
      setGithubCodeChanges(null);
      setGithubCodePaths([]);
      setGithubCreatePathText("");
    } catch (error) {
      setGithubIssuePlanError(error.message || "Could not create an implementation plan.");
    } finally {
      setGithubIssuePlanLoading(false);
    }
  };

  const decideGithubIssuePlan = async (decision) => {
    if (!githubIssuePlan?.plan_id || !githubAuth.csrfToken) return;
    setGithubIssuePlanError("");
    try {
      const response = await fetch(`${API_URL}/auth/github/issue-plans/${githubIssuePlan.plan_id}/decision`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": githubAuth.csrfToken },
        body: JSON.stringify({ decision }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not update the plan status.");
      setGithubIssuePlan(data);
    } catch (error) {
      setGithubIssuePlanError(error.message || "Could not update the plan status.");
    }
  };

  const changeGithubCode = async (action, endpoint = null, body = null) => {
    if (!githubAuth.csrfToken || !githubIssuePlan?.plan_id) return;
    setGithubCodeLoading(true);
    setGithubIssuePlanError("");
    try {
      const target = endpoint || `/auth/github/issue-plans/${githubIssuePlan.plan_id}/code-changes`;
      const response = await fetch(`${API_URL}${target}`, {
        method: action,
        credentials: "include",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": githubAuth.csrfToken },
        ...(body ? { body: JSON.stringify(body) } : {}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not update generated code changes.");
      setGithubCodeChanges(data);
    } catch (error) {
      setGithubIssuePlanError(error.message || "Could not update generated code changes.");
    } finally {
      setGithubCodeLoading(false);
    }
  };

  const generateGithubCode = () => changeGithubCode("POST", null, {
    file_paths: githubCodePaths,
    create_paths: githubCreatePathText.split(",").map((path) => path.trim()).filter(Boolean),
  });
  const decideGithubCode = (decision) => changeGithubCode("POST", `/auth/github/issue-code-changes/${githubCodeChanges.change_id}/decision`, { decision });
  const applyGithubCode = () => changeGithubCode("POST", `/auth/github/issue-code-changes/${githubCodeChanges.change_id}/apply`);

  const disconnectGithub = async () => {
    setGithubDisconnecting(true);
    try {
      const response = await fetch(`${API_URL}/auth/github/disconnect`, {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": githubAuth.csrfToken },
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not disconnect GitHub.");
      }
      await loadGithubAuthStatus();
      setGithubAuth((current) => ({
        ...current,
        notice: data.remote_revoked
          ? "Local session ended and GitHub authorization was revoked."
          : data.remote_revoke_attempted
            ? "Local session ended. GitHub revocation could not be confirmed; review the GitHub account's authorized applications if needed."
            : "Local session ended. GitHub authorization remains active for another DevPilot session.",
      }));
    } catch (error) {
      setGithubAuth((current) => ({ ...current, error: error.message || "Could not disconnect GitHub." }));
    } finally {
      setGithubDisconnecting(false);
    }
  };


  // AI Dependency Analyzer
  const analyzeDependencies = async () => {
    if (!selectedProject?.project_id) {
      setDependencyError("Please select a project first.");
      return;
    }

    setDependencyLoading(true);
    setDependencyError("");
    setDependencyResult(null);

    try {
      const response = await fetch(`${API_URL}/analyze-dependencies`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Dependency analysis failed.");
      }

      setDependencyResult(data);
    } catch (error) {
      setDependencyError(
        error.message || "Could not analyze project dependencies."
      );
    } finally {
      setDependencyLoading(false);
    }
  };


  // AI Project Health Dashboard
  const runProjectHealthCheck = async () => {
    if (!selectedProject?.project_id) {
      setHealthError("Please select a project first.");
      return;
    }

    setHealthLoading(true);
    setHealthError("");
    setHealthResult(null);

    try {
      const response = await fetch(`${API_URL}/project-health`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Project health check failed.");
      }

      setHealthResult(data);
    } catch (error) {
      setHealthError(error.message || "Could not complete project health checks.");
    } finally {
      setHealthLoading(false);
    }
  };

  // AI Project Health Score Calculation (prefers structured backend scores)
  const calculateProjectHealthScore = (result) => {
    if (
      result?.health_score &&
      typeof result.health_score.complete === "boolean"
    ) {
      return result.health_score;
    }

    const checks = result?.health_checks;

    if (!checks) {
      return { complete: false, score: null, breakdown: {} };
    }

    const structuredReviewScore = checks.code_review?.result?.score;
    const reviewText = checks.code_review?.result?.review || "";
    const reviewMatch = reviewText.match(
      /\*\*Score:\*\*\s*(\d+(?:\.\d+)?)\s*\/\s*100/i
    );
    const reviewScore =
      typeof structuredReviewScore === "number" && Number.isFinite(structuredReviewScore)
        ? structuredReviewScore
        : reviewMatch
        ? Number(reviewMatch[1])
        : null;

    const testResult = checks.testing?.result;
    const testingScore =
      checks.testing?.status === "completed" &&
      Number.isFinite(testResult?.total_tests) &&
      testResult.total_tests > 0 &&
      Number.isFinite(testResult?.passed)
        ? (testResult.passed / testResult.total_tests) * 100
        : null;

    const securityResult = checks.security?.result;
    const securityScore =
      checks.security?.status === "completed" &&
      Number.isFinite(securityResult?.high) &&
      Number.isFinite(securityResult?.medium) &&
      Number.isFinite(securityResult?.low)
        ? Math.max(0, 100 -
            securityResult.high * 30 -
            securityResult.medium * 15 -
            securityResult.low * 5)
        : null;

    const dependencyResult = checks.dependencies?.result;
    const dependencyScore =
      checks.dependencies?.status === "completed" &&
      Number.isFinite(dependencyResult?.total_imports_not_declared)
        ? Math.max(0, 100 -
            dependencyResult.total_imports_not_declared * 20)
        : null;

    const breakdown = {
      codeReview: reviewScore,
      testing: testingScore,
      security: securityScore,
      dependencies: dependencyScore,
    };

    const complete = Object.values(breakdown).every(
      (value) => Number.isFinite(value)
    );

    if (!complete) {
      return { complete: false, score: null, breakdown };
    }

    const score = Math.round(
      reviewScore * 0.4 +
      testingScore * 0.3 +
      securityScore * 0.2 +
      dependencyScore * 0.1
    );

    const category =
      score >= 90 ? "Excellent" :
      score >= 75 ? "Good" :
      score >= 60 ? "Needs Improvement" : "Critical";

    return { complete: true, score, category, breakdown };
  };
  // Backend health
  useEffect(() => {
    fetch(`${API_URL}/health`)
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

    loadProjects();
    loadGithubAuthStatus();
  }, []);

  // Open project
  const handleOpenProject = async (project) => {
    setSelectedProject(project);
    setProjectFiles([]);
    setSelectedFile(null);
    setFilesError("");

    setRunResult(null);
    setRunError("");
    setRunInput("");

    setDebugResult("");
    setDebugError("");

    setRepairPreview(null);
    setRepairError("");
    setRepairApplied(false);
    setApplyResult(null);
    setRollbackError("");
    setRollbackResult(null);

    setReviewResult(null);
    setReviewError("");

    setTestGenerationResult(null);
    setTestRunResult(null);
    setTestError("");

    setOptimizationResult(null);
    setOptimizationError("");
    setOptimizationApplyResult(null);

    setFilesLoading(true);

    try {
      const response = await fetch(
        `${API_URL}/projects/${project.project_id}/files`
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not load project files.");
      }

      setProjectFiles(data.files || []);
    } catch (error) {
      setFilesError(error.message || "Failed to load project files.");
    } finally {
      setFilesLoading(false);
    }
  };

  // Generate AI development plan
  const handlePlanSubmit = async () => {
    if (!task.trim()) {
      setTaskError("Please enter a software development task.");
      return;
    }

    setPlanning(true);
    setTaskError("");
    setPlan("");
    setApproved(false);
    setAiResponse("");
    setGeneratedProject(null);

    try {
      const response = await fetch(`${API_URL}/plan`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ task }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "AI planning failed.");
      }

      setPlan(data.plan);
    } catch (error) {
      setTaskError(error.message || "Could not generate the plan.");
    } finally {
      setPlanning(false);
    }
  };

  // Approve development plan
  const handleApprovePlan = () => {
    if (!plan) return;

    setApproved(true);
    setTaskError("");
  };

  // Generate code
  const handleCodeSubmit = async () => {
    if (!approved) {
      setTaskError("Please approve the development plan first.");
      return;
    }

    setLoading(true);
    setTaskError("");
    setAiResponse("");

    try {
      const response = await fetch(`${API_URL}/task`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ task }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Code generation failed.");
      }

      setAiResponse(data.response);
      setCompletedTasks((previous) => previous + 1);
    } catch (error) {
      setTaskError(error.message || "Could not generate code.");
    } finally {
      setLoading(false);
    }
  };

  // Generate complete project
  const handleGenerateProject = async () => {
    if (!approved) {
      setTaskError("Please approve the development plan first.");
      return;
    }

    setProjectGenerating(true);
    setTaskError("");
    setGeneratedProject(null);

    try {
      const response = await fetch(`${API_URL}/generate-project`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ task }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Project generation failed.");
      }

      setGeneratedProject(data);
      setCompletedTasks((previous) => previous + 1);

      await loadProjects();

      await handleOpenProject({
        project_name: data.project_name,
        project_id: data.project_id,
        project_path: data.project_path,
        files_count: data.total_files,
      });
    } catch (error) {
      setTaskError(error.message || "Could not generate the project.");
    } finally {
      setProjectGenerating(false);
    }
  };

  // Run selected project
  const handleRunProject = async () => {
    if (!selectedProject) {
      setRunError("Please select a project first.");
      return;
    }

    setRunLoading(true);
    setRunError("");
    setRunResult(null);

    setDebugResult("");
    setDebugError("");

    setRepairPreview(null);
    setRepairError("");
    setRepairApplied(false);
    setApplyResult(null);

    try {
      const response = await fetch(
        `${API_URL}/projects/${selectedProject.project_id}/run`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            input_data: runInput,
          }),
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(
          data.detail || data.message || "Project execution failed."
        );
      }

      setRunResult(data);
    } catch (error) {
      setRunError(error.message || "Could not run the project.");
    } finally {
      setRunLoading(false);
    }
  };

  // AI Debugger
  const handleDebugProject = async () => {
    if (!selectedProject || !runResult) {
      setDebugError(
        "Run a project first so the debugger has execution details."
      );
      return;
    }

    setDebugLoading(true);
    setDebugError("");
    setDebugResult("");

    try {
      const response = await fetch(`${API_URL}/debug-project`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
          return_code: runResult.return_code ?? 1,
          stdout: runResult.stdout || "",
          stderr: runResult.stderr || "",
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "AI debugging failed.");
      }

      setDebugResult(data.analysis || "The debugger returned no analysis.");
    } catch (error) {
      setDebugError(error.message || "Could not analyze the project error.");
    } finally {
      setDebugLoading(false);
    }
  };

  // Prepare AI repair preview
  const handlePrepareRepair = async () => {
    if (!selectedProject || !runResult) {
      setRepairError("Run a project first.");
      return;
    }

    if (runResult.return_code === 0 && !runResult.timed_out) {
      setRepairError("There is no execution error to repair.");
      return;
    }

    setRepairLoading(true);
    setRepairError("");
    setRepairPreview(null);
    setRepairApplied(false);
    setApplyResult(null);

    try {
      const response = await fetch(`${API_URL}/prepare-repair`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
          return_code: runResult.return_code ?? 1,
          stdout: runResult.stdout || "",
          stderr: runResult.stderr || "",
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not prepare AI repair.");
      }

      setRepairPreview(data);
    } catch (error) {
      setRepairError(error.message || "AI repair preparation failed.");
    } finally {
      setRepairLoading(false);
    }
  };

  // Prepare a source-based bug-fix preview for the selected project.
  const handlePrepareBugFix = async () => {
    if (!selectedProject?.project_id) {
      setRepairError("Select a project before looking for bugs.");
      return;
    }

    setRepairLoading(true);
    setRepairError("");
    setRepairPreview(null);
    setRepairApplied(false);
    setApplyResult(null);
    setRollbackError("");
    setRollbackResult(null);

    try {
      const response = await fetch(`${API_URL}/prepare-bug-fix`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_id: selectedProject.project_id }),
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "Could not prepare a bug-fix preview.");
      }
      if (data.status !== "preview_ready" || !data.repair_id) {
        throw new Error("The backend did not return a valid repair preview.");
      }

      setRepairPreview(data);
    } catch (error) {
      setRepairError(error.message || "Could not prepare a bug-fix preview.");
    } finally {
      setRepairLoading(false);
    }
  };

  const handleCancelBugFix = () => {
    setRepairPreview(null);
    setRepairError("");
    setRepairApplied(false);
    setApplyResult(null);
    setRollbackError("");
    setRollbackResult(null);
  };

  // Apply repair only after explicit approval
  const handleApplyRepair = async () => {
    if (!repairPreview?.repair_id) {
      setRepairError("No repair preview is available.");
      return;
    }

    if (
      !window.confirm(
        "Are you sure you want to approve and apply these code changes? Original files will be backed up."
      )
    ) {
      return;
    }

    setApplyLoading(true);
    setRepairError("");
    setApplyResult(null);

    try {
      const response = await fetch(`${API_URL}/apply-repair`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          repair_id: repairPreview.repair_id,
          approved: true,
        }),
      });

      const data = await response.json();

      if (
        !response.ok ||
        data.status !== "success" ||
        data.repair_id !== repairPreview.repair_id
      ) {
        throw new Error(data.detail || "Could not apply the repair.");
      }

      setApplyResult(data);
      setRepairApplied(true);
      setRollbackError("");
      setRollbackResult(null);

      try {
        const filesResponse = await fetch(
          `${API_URL}/projects/${selectedProject.project_id}/files`
        );
        const filesData = await filesResponse.json();

        if (filesResponse.ok) {
          setProjectFiles(filesData.files || []);

          if (selectedFile) {
            const updatedFile = (filesData.files || []).find(
              (file) => file.file_path === selectedFile.file_path
            );
            if (updatedFile) setSelectedFile(updatedFile);
          }
        } else {
          setFilesError("The repair was applied, but the project file list could not be refreshed.");
        }
      } catch {
        setFilesError("The repair was applied, but the project file list could not be refreshed.");
      }
    } catch (error) {
      setRepairError(error.message || "Could not apply the repair.");
    } finally {
      setApplyLoading(false);
    }
  };

  const handleRollbackRepair = async () => {
    const repairId = applyResult?.repair_id;
    if (!selectedProject?.project_id || !repairId) {
      setRollbackError("The applied repair details are unavailable.");
      return;
    }

    if (!window.confirm("Roll back the files changed by this repair?")) {
      return;
    }

    setRollbackLoading(true);
    setRollbackError("");
    setRollbackResult(null);

    try {
      const response = await fetch(`${API_URL}/rollback-repair`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
          repair_id: repairId,
        }),
      });

      const data = await response.json();
      if (!response.ok || data.status !== "success" || data.repair_id !== repairId) {
        throw new Error(data.detail || "Could not roll back the repair.");
      }

      setRollbackResult(data);

      try {
        const filesResponse = await fetch(
          `${API_URL}/projects/${selectedProject.project_id}/files`
        );
        const filesData = await filesResponse.json();
        if (filesResponse.ok) {
          setProjectFiles(filesData.files || []);
          if (selectedFile) {
            const updatedFile = (filesData.files || []).find(
              (file) => file.file_path === selectedFile.file_path
            );
            if (updatedFile) setSelectedFile(updatedFile);
          }
        } else {
          setFilesError("Rollback completed, but the project file list could not be refreshed.");
        }
      } catch {
        setFilesError("Rollback completed, but the project file list could not be refreshed.");
      }
    } catch (error) {
      setRollbackError(error.message || "Could not roll back the repair.");
    } finally {
      setRollbackLoading(false);
    }
  };

  // AI Code Review
  const handleCodeReview = async () => {
    if (!selectedProject) {
      setReviewError("Please select a project first.");
      return;
    }

    setReviewLoading(true);
    setReviewError("");
    setReviewResult(null);

    try {
      const response = await fetch(`${API_URL}/review-project`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Code review failed.");
      }

      setReviewResult(data);
    } catch (error) {
      setReviewError(error.message || "Could not complete code review.");
    } finally {
      setReviewLoading(false);
    }
  };

  // Generate AI Unit Tests
  const handleGenerateUnitTests = async () => {
    if (!selectedProject) {
      setTestError("Please select a project first.");
      return;
    }

    setTestGenerating(true);
    setTestError("");
    setTestGenerationResult(null);
    setTestRunResult(null);

    try {
      const response = await fetch(`${API_URL}/generate-unit-tests`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unit test generation failed.");
      }

      setTestGenerationResult(data);
    } catch (error) {
      setTestError(error.message || "Could not generate unit tests.");
    } finally {
      setTestGenerating(false);
    }
  };

  // Run Generated Unit Tests
  const handleRunUnitTests = async () => {
    if (!selectedProject) {
      setTestError("Please select a project first.");
      return;
    }

    setTestRunning(true);
    setTestError("");
    setTestRunResult(null);

    try {
      const response = await fetch(
        `${API_URL}/run-unit-tests/${selectedProject.project_id}`,
        {
          method: "POST",
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unit test execution failed.");
      }

      setTestRunResult(data);
    } catch (error) {
      setTestError(error.message || "Could not run unit tests.");
    } finally {
      setTestRunning(false);
    }
  };

  // Analyze the selected project and prepare an optimization preview.
  const handleOptimizeCode = async () => {
    if (!selectedProject) {
      setOptimizationError("Please select a project first.");
      return;
    }

    setOptimizationLoading(true);
    setOptimizationError("");
    setOptimizationResult(null);
    setOptimizationApplyResult(null);

    try {
      const response = await fetch(`${API_URL}/optimize-code`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "AI code optimization failed.");
      }

      setOptimizationResult(data);
    } catch (error) {
      setOptimizationError(error.message || "Could not optimize the project.");
    } finally {
      setOptimizationLoading(false);
    }
  };

  // Apply optimization only after the user explicitly approves the preview.
  const handleApplyOptimization = async () => {
    if (!selectedProject || optimizationResult?.status !== "preview_ready") {
      setOptimizationError("There is no optimization preview ready to apply.");
      return;
    }

    if (
      !window.confirm(
        "Approve and apply the proposed optimizations? The backend will create a backup of the original files."
      )
    ) {
      return;
    }

    setOptimizationApplying(true);
    setOptimizationError("");
    setOptimizationApplyResult(null);

    try {
      const response = await fetch(`${API_URL}/apply-optimization`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
          approved: true,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Could not apply the optimization.");
      }

      setOptimizationApplyResult(data);

      // Refresh the Project Explorer so it displays the updated source files.
      const filesResponse = await fetch(
        `${API_URL}/projects/${selectedProject.project_id}/files`
      );
      const filesData = await filesResponse.json();

      if (filesResponse.ok) {
        setProjectFiles(filesData.files || []);

        if (selectedFile) {
          const updatedFile = (filesData.files || []).find(
            (file) => file.file_path === selectedFile.file_path
          );

          if (updatedFile) {
            setSelectedFile(updatedFile);
          }
        }
      }
    } catch (error) {
      setOptimizationError(error.message || "Could not apply the optimization.");
    } finally {
      setOptimizationApplying(false);
    }
  };


  // AI Security Scanner
  const handleSecurityScan = async () => {
    if (!selectedProject) {
      setSecurityScanError("Please select a project first.");
      return;
    }

    setSecurityScanLoading(true);
    setSecurityScanError("");
    setSecurityScanResult(null);

    try {
      const response = await fetch(`${API_URL}/security-scan`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          project_id: selectedProject.project_id,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Security scan failed.");
      }

      setSecurityScanResult(data);
    } catch (error) {
      setSecurityScanError(
        error.message || "Could not scan the project."
      );
    } finally {
      setSecurityScanLoading(false);
    }
  };


  // Changing task requires a new plan
  const handleTaskChange = (event) => {
    setTask(event.target.value);
    setPlan("");
    setApproved(false);
    setAiResponse("");
    setTaskError("");
    setGeneratedProject(null);
  };

  // Detect execution errors
  const hasExecutionError =
    runResult &&
    (runResult.return_code !== 0 || runResult.timed_out === true);

  // Prefer structured review score from the backend; fall back to legacy prose
  const reviewScoreMatch = reviewResult?.review?.match(
    /Score:\s*\**\s*(\d{1,3})\s*\/\s*100/i
  );

  const reviewScore =
    typeof reviewResult?.score === "number" && Number.isFinite(reviewResult.score)
      ? Math.min(100, Math.max(0, reviewResult.score))
      : reviewScoreMatch
      ? Math.min(100, Math.max(0, Number(reviewScoreMatch[1])))
      : null;

  const reviewScoreLabel =
    reviewScore === null
      ? ""
      : reviewScore >= 90
      ? "Excellent Code Quality"
      : reviewScore >= 75
      ? "Good Code Quality"
      : reviewScore >= 50
      ? "Average Code Quality"
      : "Needs Improvement";

  // The API preview may be returned as an array or as an object keyed by file path.
  const optimizationPreviewEntries = (() => {
    const preview = optimizationResult?.preview;

    if (Array.isArray(preview)) {
      return preview.map((change, index) => ({
        ...change,
        path: change.path || change.file_path || `Changed file ${index + 1}`,
      }));
    }

    if (preview && typeof preview === "object") {
      return Object.entries(preview).map(([path, change]) => ({
        ...(change || {}),
        path: change?.path || change?.file_path || path,
      }));
    }

    return [];
  })();

  const optimizationChangedCount = Array.isArray(optimizationResult?.files_changed)
    ? optimizationResult.files_changed.length
    : Number(optimizationResult?.files_changed || optimizationPreviewEntries.length);

  // Calculate score for the currently displayed health report
  const projectHealthScore = healthResult
    ? calculateProjectHealthScore(healthResult)
    : null;
  const recommendationPriorityStyles = {
    High: { color: "#9f2d20", background: "#fff0ed", border: "#f2a99d" },
    Medium: { color: "#a64b00", background: "#fff5e8", border: "#ffc680" },
    Low: { color: "#263b63", background: "#eef2fa", border: "#b8c5df" },
  };

  return (
    <div className="app">
      <aside className="sidebar">
        <h2>DevPilot AI</h2>
        <p className="subtitle">AI Software Engineer</p>

        <nav>
          <p
            className={
              !showCodeReview &&
              !showUnitTesting &&
              !showCodeOptimization &&
              !showSecurityScanner &&
              !showDependencyAnalyzer &&
              !showProjectHealth &&
              !showAutoBugFix
                ? "active"
                : ""
            }
            onClick={() => {
              setShowCodeReview(false);
              setShowUnitTesting(false);
              setShowCodeOptimization(false);
              setShowSecurityScanner(false);
              setShowDependencyAnalyzer(false);
              setShowProjectHealth(false);
              setShowAutoBugFix(false);
            }}
            style={{ cursor: "pointer" }}
          >
            Dashboard
          </p>

          <p>Repositories</p>
          <p>Tasks</p>

          <p
            className={showCodeReview ? "active" : ""}
            onClick={() => {
  setShowCodeReview(true);
  setShowUnitTesting(false);
  setShowCodeOptimization(false);
  setShowSecurityScanner(false);
  setShowDependencyAnalyzer(false);
  setShowProjectHealth(false);
  setShowAutoBugFix(false);
}}
            style={{ cursor: "pointer" }}
          >
            Code Reviews
          </p>

          <p
            className={showCodeOptimization ? "active" : ""}
            onClick={() => {
  setShowCodeOptimization(true);
  setShowCodeReview(false);
  setShowUnitTesting(false);
  setShowSecurityScanner(false);
  setShowDependencyAnalyzer(false);
  setShowProjectHealth(false);
  setShowAutoBugFix(false);
}}
            style={{ cursor: "pointer" }}
          >
            Code Optimization
          </p>


          <p
            className={showSecurityScanner ? "active" : ""}
           onClick={() => {
  setShowSecurityScanner(true);
  setShowCodeReview(false);
  setShowUnitTesting(false);
  setShowCodeOptimization(false);
  setShowDependencyAnalyzer(false);
  setShowProjectHealth(false);
  setShowAutoBugFix(false);
}}
            style={{ cursor: "pointer" }}
          >
            Security Scanner
          </p>


          <p
            className={showDependencyAnalyzer ? "active" : ""}
            onClick={() => {
              setShowDependencyAnalyzer(true);
              setShowSecurityScanner(false);
              setShowCodeReview(false);
              setShowUnitTesting(false);
              setShowCodeOptimization(false);
              setShowProjectHealth(false);
              setShowAutoBugFix(false);
            }}
            style={{ cursor: "pointer" }}
          >
            Dependency Analyzer
          </p>



          <p
            className={showUnitTesting ? "active" : ""}
            onClick={() => {
  setShowUnitTesting(true);
  setShowCodeReview(false);
  setShowCodeOptimization(false);
  setShowSecurityScanner(false);
  setShowDependencyAnalyzer(false);
  setShowProjectHealth(false);
  setShowAutoBugFix(false);
}}
            style={{ cursor: "pointer" }}
          >
            Unit Testing
          </p>

          <p
            className={showProjectHealth ? "active" : ""}
            onClick={() => {
              setShowProjectHealth(true);
              setShowDependencyAnalyzer(false);
              setShowSecurityScanner(false);
              setShowCodeReview(false);
              setShowUnitTesting(false);
              setShowCodeOptimization(false);
              setShowAutoBugFix(false);
            }}
            style={{ cursor: "pointer" }}
          >
            Project Health
          </p>

          <p
            className={showAutoBugFix ? "active" : ""}
            onClick={() => {
              setShowAutoBugFix(true);
              setShowProjectHealth(false);
              setShowDependencyAnalyzer(false);
              setShowSecurityScanner(false);
              setShowCodeReview(false);
              setShowUnitTesting(false);
              setShowCodeOptimization(false);
            }}
            style={{ cursor: "pointer" }}
          >
            AI Auto Bug Fixing
          </p>
          <p>Settings</p>
        </nav>
      </aside>

      <main className="main">
        <header>
          <h1>
            {showAutoBugFix
              ? "AI Auto Bug Fixing"
              : showProjectHealth
              ? "AI Project Health Dashboard"
              : showDependencyAnalyzer
              ? "AI Dependency Analyzer"
              : showSecurityScanner
              ? "AI Security Scanner"
              : showCodeReview
              ? "AI Code Review"
              : showUnitTesting
              ? "AI Unit Testing"
              : showCodeOptimization
              ? "AI Code Optimization"
              : "Dashboard"}
          </h1>

          
<p>
  {showAutoBugFix
    ? "Find project bugs, review a proposed fix, approve it explicitly, then inspect test verification."
    : showProjectHealth
    ? "Check code quality, testing, security, dependencies, and project health."
    : showDependencyAnalyzer
    ? "Analyze project dependencies, check package versions, and identify known vulnerabilities."
    : showSecurityScanner
    ? "Scan your projects for potential security vulnerabilities."
    : showCodeReview
    ? "Analyze your generated projects with AI and identify code quality issues."
    : showUnitTesting
    ? "Generate and execute automated unit tests for your projects."
    : showCodeOptimization
    ? "Find meaningful improvements, review proposed changes, and apply them safely."
    : "Welcome to your AI software engineering workspace."}
</p>

        </header>

        {/* AI Code Review Page */}
        {showCodeReview && (
          <section className="welcome">
            <h2>AI Code Review System</h2>

            <p>
              Select a project in Project Explorer first, then start an AI
              review. DevPilot AI will analyze your source files and provide
              recommendations.
            </p>

            <div className="task-form">
              <h3>Selected Project</h3>

              {selectedProject ? (
                <div className="ai-result">
                  <p>
                    <strong>Project:</strong> {selectedProject.project_name}
                  </p>
                  <p>
                    <strong>Project ID:</strong> {selectedProject.project_id}
                  </p>
                  <p>
                    <strong>Files loaded:</strong> {projectFiles.length}
                  </p>
                </div>
              ) : (
                <p className="error-message">
                  No project selected. Return to Dashboard and select a
                  project in Project Explorer.
                </p>
              )}

              <button
                type="button"
                onClick={handleCodeReview}
                disabled={!selectedProject || reviewLoading || filesLoading}
              >
                {reviewLoading
                  ? "Analyzing Project..."
                  : "Start AI Code Review"}
              </button>
            </div>

            {reviewError && (
              <div className="error-message">
                <strong>Review error:</strong> {reviewError}
              </div>
            )}

            {reviewResult && (
              <section className="ai-result">
                <h2>Code Review Completed!</h2>

                <p>
                  <strong>Project:</strong> {reviewResult.project_name}
                </p>

                <p>
                  <strong>Files reviewed:</strong>{" "}
                  {reviewResult.files_reviewed}
                </p>

                <p>
                  <strong>Files modified:</strong>{" "}
                  {reviewResult.files_modified ? "Yes" : "No"}
                </p>

                <div
                  style={{
                    background: "#151b2b",
                    padding: "25px",
                    borderRadius: "14px",
                    marginTop: "25px",
                    marginBottom: "25px",
                    color: "#ffffff",
                  }}
                >
                  <h3
                    style={{
                      color: "#ff8a3d",
                      marginTop: 0,
                      fontSize: "20px",
                    }}
                  >
                    Overall Code Quality Score
                  </h3>

                  {reviewScore !== null ? (
                    <>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: "12px",
                          flexWrap: "wrap",
                        }}
                      >
                        <h1
                          style={{
                            fontSize: "46px",
                            margin: "10px 0",
                            color: "#ffffff",
                          }}
                        >
                          {reviewScore}/100
                        </h1>

                        <span
                          style={{
                            background: "#166534",
                            color: "#dcfce7",
                            padding: "7px 13px",
                            borderRadius: "20px",
                            fontSize: "13px",
                            fontWeight: "600",
                          }}
                        >
                          {reviewScoreLabel}
                        </span>
                      </div>

                      <div
                        style={{
                          background: "#374151",
                          height: "12px",
                          width: "100%",
                          borderRadius: "10px",
                          overflow: "hidden",
                          marginTop: "12px",
                        }}
                      >
                        <div
                          style={{
                            width: `${reviewScore}%`,
                            height: "100%",
                            background: "#22c55e",
                            borderRadius: "10px",
                            transition: "width 0.5s ease",
                          }}
                        />
                      </div>

                      <p
                        style={{
                          color: "#cbd5e1",
                          fontSize: "13px",
                          marginBottom: 0,
                        }}
                      >
                        Score generated by AI based on the source code review.
                      </p>
                    </>
                  ) : (
                    <p>
                      No numerical score was found in the AI review report.
                    </p>
                  )}
                </div>

                <h3>Complete AI Review Report</h3>

                <pre
                  style={{
                    whiteSpace: "pre-wrap",
                    overflowWrap: "anywhere",
                    lineHeight: "1.7",
                    padding: "20px",
                  }}
                >
                  {reviewResult.review}
                </pre>

                <p className="approval-message">
                  This review provides recommendations only. Your original
                  project files have not been modified.
                </p>
              </section>
            )}
          </section>
        )}

        {/* AI Code Optimization Page */}
        {showCodeOptimization && (
          <section className="welcome">
            <h2>AI Code Optimization System</h2>

            <p>
              DevPilot AI analyzes your selected project and looks for meaningful
              improvements. It shows a preview first; your source files are not
              changed unless you approve the optimization.
            </p>

            <div className="task-form">
              <h3>Selected Project</h3>

              {selectedProject ? (
                <div className="ai-result">
                  <p>
                    <strong>Project:</strong> {selectedProject.project_name}
                  </p>
                  <p>
                    <strong>Project ID:</strong> {selectedProject.project_id}
                  </p>
                  <p>
                    <strong>Files loaded:</strong> {projectFiles.length}
                  </p>
                </div>
              ) : (
                <p className="error-message">
                  No project selected. Return to Dashboard and select a project
                  in Project Explorer first.
                </p>
              )}




              <button
                type="button"
                onClick={handleOptimizeCode}
                disabled={
                  !selectedProject ||
                  optimizationLoading ||
                  optimizationApplying ||
                  filesLoading
                }
              >
                {optimizationLoading
                  ? "Analyzing Code..."
                  : "1. Analyze & Optimize Code"}
              </button>

              <p className="run-security-note">
                Optimization is preview-only at first. Review the proposed code
                before approving any changes.
              </p>
            </div>

            {optimizationError && (
              <div className="error-message">
                <strong>Optimization error:</strong> {optimizationError}
              </div>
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
                  Your original project files have not been modified. This is a
                  valid result when the project is already efficient for its
                  current size and purpose.
                </p>
              </section>
            )}

            {optimizationResult?.status === "preview_ready" && (
              <section className="ai-result">
                <h2>AI Optimization Preview Ready</h2>

                <p>
                  <strong>Project:</strong>{" "}
                  {selectedProject?.project_name}
                </p>
                <p>
                  <strong>Files proposed for change:</strong>{" "}
                  {optimizationChangedCount}
                </p>

                {optimizationResult.analysis && (
                  <>
                    <h3>Optimization Analysis</h3>
                    <pre>{optimizationResult.analysis}</pre>
                  </>
                )}

                {optimizationPreviewEntries.length > 0 ? (
                  optimizationPreviewEntries.map((change, index) => {
                    const originalFile = projectFiles.find(
                      (file) => file.file_path === change.path
                    );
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

                    return (
                      <div
                        className="repair-change"
                        key={`${change.path}-${index}`}
                      >
                        <h3>{change.path}</h3>

                        {change.reason && (
                          <p>
                            <strong>Reason:</strong> {change.reason}
                          </p>
                        )}

                        <h4>Original Code</h4>
                        <pre>{originalCode}</pre>

                        <h4>Proposed Optimized Code</h4>
                        <pre>{optimizedCode}</pre>
                      </div>
                    );
                  })
                ) : (
                  <p>
                    The optimization analysis completed, but no file-by-file
                    preview was returned. Do not apply changes without a
                    reviewable preview.
                  </p>
                )}

                {optimizationChangedCount > 0 &&
                  optimizationPreviewEntries.length > 0 &&
                  !optimizationApplyResult && (
                    <div className="repair-approval-controls">
                      <h3>Approval Required</h3>
                      <p>
                        Review the proposed changes carefully. If you approve,
                        the backend will back up the original files before
                        applying the optimization.
                      </p>

                      <button
                        type="button"
                        className="approve-button"
                        onClick={handleApplyOptimization}
                        disabled={optimizationApplying || optimizationLoading}
                      >
                        {optimizationApplying
                          ? "Applying Approved Optimization..."
                          : "Approve & Apply Optimization"}
                      </button>
                    </div>
                  )}

                {optimizationChangedCount === 0 && (
                  <p className="approval-message">
                    No files need to be changed. Your project remains untouched.
                  </p>
                )}
              </section>
            )}

            {optimizationApplyResult && (
              <section className="ai-result project-success">
                <h2>Optimization Applied Successfully!</h2>

                <p>
                  <strong>Status:</strong>{" "}
                  {optimizationApplyResult.status || "success"}
                </p>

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
                    <p>
                      <strong>Backup location:</strong>
                    </p>
                    <pre>{optimizationApplyResult.backup_location}</pre>
                  </>
                )}

                <p>
                  {optimizationApplyResult.message ||
                    "The approved optimization has been applied."}
                </p>

                <p className="approval-message">
                  Project Explorer files have been refreshed. Run the project
                  and its unit tests to verify the changes.
                </p>

                <button
                  type="button"
                  className="run-project-button"
                  onClick={handleRunProject}
                  disabled={runLoading || optimizationApplying}
                >
                  {runLoading ? "Running Project..." : "▶ Run Project to Verify"}
                </button>
              </section>
            )}
          </section>
        )}


        {/* AI Security Scanner Page */}
        {showSecurityScanner && (
          <section className="welcome">
            <h2>AI Security Scanner</h2>

            <p>
              Scan your selected project for potential security
              vulnerabilities, unsafe code patterns, and Python syntax errors.
            </p>

            <div className="task-form">
              <h3>Selected Project</h3>

              {selectedProject ? (
                <div className="ai-result">
                  <p>
                    <strong>Project:</strong>{" "}
                    {selectedProject.project_name}
                  </p>
                  <p>
                    <strong>Project ID:</strong>{" "}
                    {selectedProject.project_id}
                  </p>
                  <p>
                    <strong>Files loaded:</strong> {projectFiles.length}
                  </p>
                </div>
              ) : (
                <p className="error-message">
                  No project selected. Return to Dashboard and select a
                  project in Project Explorer first.
                </p>
              )}

              <button
                type="button"
                onClick={handleSecurityScan}
                disabled={
                  !selectedProject ||
                  securityScanLoading ||
                  filesLoading
                }
              >
                {securityScanLoading
                  ? "Scanning Project..."
                  : "1. Start Security Scan"}
              </button>
            </div>

            {securityScanError && (
              <div className="error-message">
                <strong>Security Scan Error:</strong>{" "}
                {securityScanError}
              </div>
            )}

            {securityScanResult && (
              <section className="ai-result">
                <h2>Security Scan Report</h2>

                <p>
                  <strong>Status:</strong>{" "}
                  {securityScanResult.status}
                </p>

                <p>
                  <strong>Files Scanned:</strong>{" "}
                  {securityScanResult.files_scanned}
                </p>

                <p>
                  <strong>Total Issues:</strong>{" "}
                  {securityScanResult.total_issues}
                </p>

                <div>
                  <p>
                    <strong>High Severity:</strong>{" "}
                    {securityScanResult.high}
                  </p>
                  <p>
                    <strong>Medium Severity:</strong>{" "}
                    {securityScanResult.medium}
                  </p>
                  <p>
                    <strong>Low Severity:</strong>{" "}
                    {securityScanResult.low}
                  </p>
                </div>

                <h3>Findings</h3>

                {securityScanResult.findings?.length > 0 ? (
                  securityScanResult.findings.map((finding, index) => (
                    <div className="ai-result" key={index}>
                      <p>
                        <strong>Issue:</strong>{" "}
                        {finding.issue || finding.message || "Security finding"}
                      </p>
                      <p>
                        <strong>Severity:</strong>{" "}
                        {finding.severity || "Unknown"}
                      </p>
                      <p>
                        <strong>File:</strong>{" "}
                        {finding.file || finding.file_path || "Not specified"}
                      </p>
                      {finding.line && (
                        <p>
                          <strong>Line:</strong> {finding.line}
                        </p>
                      )}
                        {finding.recommendation && (
                        <p>
                          <strong>Recommendation:</strong>{" "}
                          {finding.recommendation}
                        </p>
                      )}
                    </div>
                  ))
                ) : (
                  <p className="approval-message">
                    {securityScanResult.message ||
                      "No issues were detected by the configured security checks."}
                  </p>
                )}

                <p className="run-security-note">
                  This scanner performs configured static checks. A clean
                  report does not guarantee that the project is completely
                  secure.
                </p>
              </section>
            )}
          </section>
        )}


        {/* AI Dependency Analyzer Page */}
        {showDependencyAnalyzer && (
          <section className="welcome">
            <h2>AI Dependency Analyzer</h2>

            <p>
              Analyze project dependencies, identify undeclared imports,
              check package versions, and detect known vulnerabilities.
            </p>

            <div className="task-form">
              <h3>Selected Project</h3>

              {selectedProject ? (
                <div className="ai-result">
                  <p>
                    <strong>Project:</strong>{" "}
                    {selectedProject.project_name}
                  </p>
                  <p>
                    <strong>Project ID:</strong>{" "}
                    {selectedProject.project_id}
                  </p>
                </div>
              ) : (
                <p className="error-message">
                  No project selected. Return to Dashboard and select a
                  project in Project Explorer first.
                </p>
              )}

              <button
                type="button"
                onClick={analyzeDependencies}
                disabled={!selectedProject || dependencyLoading}
              >
                {dependencyLoading
                  ? "Analyzing Dependencies..."
                  : "Analyze Dependencies"}
              </button>
            </div>

            {dependencyError && (
              <div className="error-message">
                <strong>Analysis Error:</strong> {dependencyError}
              </div>
            )}

            {dependencyResult && (
              <section className="ai-result">
                <h2>Dependency Analysis Report</h2>

                <p>
                  <strong>Status:</strong>{" "}
                  {dependencyResult.status}
                </p>

                <p>
                  <strong>Requirements File:</strong>{" "}
                  {dependencyResult.requirements_found
                    ? "Found"
                    : "Not Found"}
                </p>

                <p>
                  <strong>Declared Dependencies:</strong>{" "}
                  {dependencyResult.total_declared}
                </p>

                <p>
                  <strong>Undeclared Imports:</strong>{" "}
                  {dependencyResult.total_imports_not_declared}
                </p>

                <h3>Declared Dependencies</h3>

                {dependencyResult.declared_dependencies?.length > 0 ? (
                  dependencyResult.declared_dependencies.map(
                    (dependency, index) => (
                      <div className="ai-result" key={index}>
                        <h3>{dependency.name}</h3>

                        <p>
                          <strong>Declared Version:</strong>{" "}
                          {dependency.declared_version}
                        </p>

                        <p>
                          <strong>Latest PyPI Version:</strong>{" "}
                          {dependency.latest_version || "Unavailable"}
                        </p>

                        <p>
                          <strong>Registry Status:</strong>{" "}
                          {dependency.registry_status}
                        </p>

                        <p>
                          <strong>Version Checked:</strong>{" "}
                          {dependency.version_to_check || "Not pinned"}
                        </p>

                        <h4>Vulnerability Report</h4>

                        <p>
                          <strong>Check Status:</strong>{" "}
                          {dependency.vulnerability_check?.status}
                        </p>

                        <p>
                          <strong>Vulnerability Records:</strong>{" "}
                          {dependency.vulnerability_check
                            ?.vulnerability_count ?? "Not available"}
                        </p>

                        {dependency.vulnerability_check
                          ?.vulnerabilities?.length > 0 ? (
                          dependency.vulnerability_check.vulnerabilities.map(
                            (vulnerability, vulnerabilityIndex) => (
                              <div className="ai-result" key={vulnerabilityIndex}>
                                <p>
                                  <strong>ID:</strong>{" "}
                                  {vulnerability.id}
                                </p>
                                <p>
                                  <strong>Summary:</strong>{" "}
                                  {vulnerability.summary}
                                </p>
                                <p>
                                  <strong>Last Modified:</strong>{" "}
                                  {vulnerability.modified || "Not available"}
                                </p>
                              </div>
                            )
                          )
                        ) : (
                          <p>
                            No vulnerability records were returned,
                            or the check was unavailable.
                          </p>
                        )}
                      </div>
                    )
                  )
                ) : (
                  <p>No external dependencies declared.</p>
                )}

                <h3>Undeclared Imports</h3>

                {dependencyResult.undeclared_imports?.length > 0 ? (
                  dependencyResult.undeclared_imports.map((item, index) => (
                    <div className="ai-result" key={index}>
                      <p>
                        <strong>Package:</strong> {item.name}
                      </p>
                      <p>
                        <strong>Import:</strong> {item.import_name}
                      </p>
                      <p>
                        <strong>Status:</strong> {item.status}
                      </p>
                    </div>
                  ))
                ) : (
                  <p className="approval-message">
                    No undeclared imports detected.
                  </p>
                )}

                <p className="run-security-note">
                  Vulnerability results depend on the available PyPI and OSV
                  data. An unavailable check does not mean a package is safe.
                </p>
              </section>
            )}
          </section>
        )}


        {/* AI Unit Testing Page */}
        {showUnitTesting && (
          <section className="welcome">
            <h2>AI Unit Testing System</h2>

            <p>
              DevPilot AI can analyze your selected project, generate pytest
              test cases, and execute them to check whether your code works
              correctly.
            </p>

            <div className="task-form">
              <h3>Selected Project</h3>

              {selectedProject ? (
                <div className="ai-result">
                  <p>
                    <strong>Project:</strong> {selectedProject.project_name}
                  </p>
                  <p>
                    <strong>Project ID:</strong> {selectedProject.project_id}
                  </p>
                  <p>
                    <strong>Files loaded:</strong> {projectFiles.length}
                  </p>
                </div>
              ) : (
                <p className="error-message">
                  No project selected. Return to Dashboard and select a project
                  in Project Explorer first.
                </p>
              )}

              <button
                type="button"
                onClick={handleGenerateUnitTests}
                disabled={
                  !selectedProject ||
                  testGenerating ||
                  testRunning ||
                  filesLoading
                }
              >
                {testGenerating
                  ? "Generating AI Tests..."
                  : "1. Generate Unit Tests"}
              </button>

              <button
                type="button"
                className="generate-project-button"
                onClick={handleRunUnitTests}
                disabled={
                  !selectedProject ||
                  testRunning ||
                  testGenerating ||
                  filesLoading
                }
              >
                {testRunning ? "Running Tests..." : "2. Run Unit Tests"}
              </button>

              <p className="run-security-note">
                Generated Python tests execute on your local machine with your
                Windows account permissions. Only test projects you trust.
              </p>
            </div>

            {testError && (
              <div className="error-message">
                <strong>Unit testing error:</strong> {testError}
              </div>
            )}

            {testGenerationResult && (
              <section className="ai-result">
                <h2>Unit Tests Generated Successfully!</h2>

                <p>
                  <strong>Project:</strong>{" "}
                  {testGenerationResult.project_name || selectedProject?.project_name}
                </p>

                <p>
                  <strong>Test files generated:</strong>{" "}
                  {testGenerationResult.files_created ??
                    testGenerationResult.total_files ??
                    testGenerationResult.generated_files?.length ??
                    "Generated"}
                </p>

                {(testGenerationResult.test_files ?? testGenerationResult.files)?.length > 0 && (
                  <>
                    <h3>Generated Test Files</h3>
                    {(testGenerationResult.test_files ?? testGenerationResult.files).map((file, index) => (
                      <p key={`${typeof file === "string" ? file : file?.filename || index}-${index}`}>📄 {typeof file === "string" ? file : file?.filename || `test_file_${index + 1}.py`}</p>
                    ))}
                  </>
                )}

                {testGenerationResult.message && (
                  <p>{testGenerationResult.message}</p>
                )}
              </section>
            )}

            {testRunResult && (
              <section className="ai-result">
                <h2>Unit Test Execution Results</h2>

                <p>
                  <strong>Project:</strong> {testRunResult.project_name}
                </p>

                <p>
                  <strong>Framework:</strong>{" "}
                  {testRunResult.framework || "pytest"}
                </p>

                <div className="cards">
                  <div className="card">
                    <h3>Total Tests</h3>
                    <h2>{testRunResult.total_tests ?? 0}</h2>
                  </div>

                  <div className="card">
                    <h3>Passed</h3>
                    <h2>{testRunResult.passed ?? 0}</h2>
                  </div>

                  <div className="card">
                    <h3>Failed</h3>
                    <h2>{testRunResult.failed ?? 0}</h2>
                  </div>
                </div>

                <p>
                  <strong>Errors:</strong> {testRunResult.errors ?? 0}
                </p>

                <p>
                  <strong>Skipped:</strong> {testRunResult.skipped ?? 0}
                </p>

                <p>
                  <strong>Status:</strong>{" "}
                  {testRunResult.status === "passed"
                    ? "All tests passed"
                    : testRunResult.status || "Completed"}
                </p>

                {testRunResult.message && <p>{testRunResult.message}</p>}

                {testRunResult.stdout && (
                  <>
                    <h3>Test Output</h3>
                    <pre>{testRunResult.stdout}</pre>
                  </>
                )}

                {testRunResult.stderr && (
                  <>
                    <h3>Test Errors / Warnings</h3>
                    <pre>{testRunResult.stderr}</pre>
                  </>
                )}
              </section>
            )}
          </section>
        )}

        {/* AI Project Health Dashboard Page */}
        {showProjectHealth && (
          <section className="welcome">
            <h2>Project Health Overview</h2>

            <p>
              Run a complete health check to review code quality, unit tests,
              security, dependencies, and optimization status.
            </p>

            {selectedProject?.project_id ? (
              <>
                <div className="card" style={{ marginTop: "20px" }}>
                  <h3>Selected Project</h3>
                  <h2>{selectedProject.project_name}</h2>
                  <p>Project ID: {selectedProject.project_id}</p>
                </div>

                <button
                  className="run-project-button"
                  onClick={runProjectHealthCheck}
                  disabled={healthLoading}
                  style={{ marginTop: "20px" }}
                >
                  {healthLoading ? "Checking Project..." : "Run Health Check"}
                </button>

                {healthLoading && (
                  <p style={{ marginTop: "15px" }}>
                    Running code review, tests, security and dependency checks, then generating recommendations...
                  </p>
                )}

                {healthError && (
                  <p className="error-message">{healthError}</p>
                )}

                {healthResult && (
                  <>
                    <div style={{ marginTop: "25px" }}>
                      <h2>Health Check Results</h2>
                      <p>
                        <strong>Project:</strong> {healthResult.project_name}
                      </p>
                      <p>
                        <strong>Overall check status:</strong>{" "}
                        {healthResult.status}
                      </p>
                    </div>

                    <section className="card" style={{ marginTop: "20px", border: "1px solid #ff8a3d" }}>
                      <h3>AI Project Health Score</h3>

                      {projectHealthScore?.complete ? (
                        <>
                          <div style={{ display: "flex", alignItems: "center", gap: "18px", flexWrap: "wrap" }}>
                            <h2 style={{ fontSize: "48px", color: "#ff8a3d", margin: 0 }}>
                              {projectHealthScore.score}
                              <span style={{ fontSize: "20px", color: "#778198" }}>/100</span>
                            </h2>
                            <div>
                              <h2 style={{ margin: 0 }}>{projectHealthScore.category}</h2>
                              <p>Calculated from four completed health checks</p>
                            </div>
                          </div>

                          <div style={{ height: "12px", background: "#e8eaf0", borderRadius: "20px", overflow: "hidden", margin: "18px 0" }}>
                            <div
                              style={{
                                width: `${projectHealthScore.score}%`,
                                height: "100%",
                                background: "linear-gradient(90deg, #f97316, #ffad63)",
                                borderRadius: "20px",
                                transition: "width 0.5s ease",
                              }}
                            />
                          </div>

                          <h3>Score Breakdown</h3>
                          {[
                            { label: "Code Review (40%)", value: projectHealthScore.breakdown.codeReview },
                            { label: "Unit Testing (30%)", value: projectHealthScore.breakdown.testing },
                            { label: "Security (20%)", value: projectHealthScore.breakdown.security },
                            { label: "Dependencies (10%)", value: projectHealthScore.breakdown.dependencies },
                          ].map((item) => (
                            <div key={item.label} style={{ marginBottom: "12px" }}>
                              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "5px" }}>
                                <strong>{item.label}</strong>
                                <strong>{Math.round(item.value)}/100</strong>
                              </div>
                              <div style={{ height: "7px", background: "#e8eaf0", borderRadius: "10px", overflow: "hidden" }}>
                                <div style={{ width: `${item.value}%`, height: "100%", background: "#ff8a3d", borderRadius: "10px" }} />
                              </div>
                            </div>
                          ))}
                        </>
                      ) : (
                        <p className="error-message">
                          Overall score unavailable. One or more health checks did not return enough data.
                          Please review the individual check results.
                        </p>
                      )}
                    </section>
                    <section className="cards" style={{ marginTop: "20px" }}>
                      <div className="card">
                        <h3>AI Code Review</h3>
                        <h2>
                          {healthResult.health_checks?.code_review?.status || "Unavailable"}
                        </h2>
                        <p>
                          Score:{" "}
                          {typeof healthResult.health_checks?.code_review?.result?.score === "number" ? `${healthResult.health_checks.code_review.result.score}/100` : healthResult.health_checks?.code_review?.result?.review?.match(/\*\*Score:\*\*\s*(\d+\/100)/i)?.[1] || "Not available"}
                        </p>
                        <p>
                          Files reviewed:{" "}
                          {healthResult.health_checks?.code_review?.result?.files_reviewed ?? 0}
                        </p>
                      </div>

                      <div className="card">
                        <h3>Unit Testing</h3>
                        <h2>
                          {healthResult.health_checks?.testing?.result?.passed ?? 0}/
                          {healthResult.health_checks?.testing?.result?.total_tests ?? 0}
                        </h2>
                        <p>
                          Status:{" "}
                          {healthResult.health_checks?.testing?.result?.status || healthResult.health_checks?.testing?.status}
                        </p>
                        <p>
                          Failed:{" "}
                          {healthResult.health_checks?.testing?.result?.failed ?? 0}
                        </p>
                      </div>

                      <div className="card">
                        <h3>Security Scanner</h3>
                        <h2>
                          {healthResult.health_checks?.security?.result?.total_issues ?? "N/A"}
                        </h2>
                        <p>Total security findings</p>
                        <p>
                          High: {healthResult.health_checks?.security?.result?.high ?? 0} | Medium: {healthResult.health_checks?.security?.result?.medium ?? 0} | Low: {healthResult.health_checks?.security?.result?.low ?? 0}
                        </p>
                      </div>

                      <div className="card">
                        <h3>Dependencies</h3>
                        <h2>
                          {healthResult.health_checks?.dependencies?.result?.total_declared ?? 0}
                        </h2>
                        <p>Declared dependencies</p>
                        <p>
                          Undeclared imports:{" "}
                          {healthResult.health_checks?.dependencies?.result?.total_imports_not_declared ?? 0}
                        </p>
                      </div>
                    </section>

                    <section className="card" style={{ marginTop: "20px" }}>
                      <h3>AI Code Optimization</h3>
                      <h2>
                        {healthResult.health_checks?.optimization?.status || "Unavailable"}
                      </h2>
                      <p>
                        {healthResult.health_checks?.optimization?.message || "No optimization information available."}
                      </p>
                      <p>
                        Run the AI Code Optimization page to analyze and improve your code.
                      </p>
                    </section>

                    <section className="ai-result">
                      <h2>Detailed Health Report</h2>

                      <p>
                        <strong>Code Review:</strong>{" "}
                        {healthResult.health_checks?.code_review?.status}
                      </p>
                      <p>
                        <strong>Testing:</strong>{" "}
                        {healthResult.health_checks?.testing?.status}
                      </p>
                      <p>
                        <strong>Security:</strong>{" "}
                        {healthResult.health_checks?.security?.status}
                      </p>
                      <p>
                        <strong>Dependencies:</strong>{" "}
                        {healthResult.health_checks?.dependencies?.status}
                      </p>
                      <p>
                        <strong>Optimization:</strong>{" "}
                        {healthResult.health_checks?.optimization?.status}
                      </p>

                      <p>
                        <strong>Report:</strong>{" "}
                        {healthResult.message}
                      </p>
                    </section>

                    <details style={{ marginTop: "20px" }}>
                      <summary style={{ cursor: "pointer", fontWeight: "bold" }}>
                        View Full AI Code Review
                      </summary>
                      <pre className="ai-result">
                        {healthResult.health_checks?.code_review?.result?.review || "No code review report available."}
                      </pre>
                    </details>
                  </>
                )}

                {(healthLoading || healthResult) && (
                  <section className="welcome" style={{ marginTop: "24px" }}>
                    <h2>AI Improvement Recommendations</h2>
                    <p>
                      Evidence-based suggestions from the completed health checks. These are informational and do not change your project files.
                    </p>

                    {healthLoading && (
                      <p style={{ color: "#778198" }}>
                        Generating recommendations from the health-check results...
                      </p>
                    )}

                    {!healthLoading && healthResult?.recommendation_status === "error" && (
                      <p className="error-message">
                        {healthResult.recommendation_error ||
                          "Recommendations could not be generated. The health-check report is still available above."}
                      </p>
                    )}

                    {!healthLoading && healthResult?.recommendation_status === "completed" && (
                      Array.isArray(healthResult.recommendations) &&
                      healthResult.recommendations.length > 0 ? (
                        healthResult.recommendations.map((recommendation, index) => {
                          const priorityStyle =
                            recommendationPriorityStyles[recommendation.priority] ||
                            recommendationPriorityStyles.Low;

                          return (
                            <article
                              className="card"
                              key={`${recommendation.priority}-${recommendation.issue}-${index}`}
                              style={{
                                marginTop: "16px",
                                borderLeft: `5px solid ${priorityStyle.color}`,
                              }}
                            >
                              <div
                                style={{
                                  display: "flex",
                                  justifyContent: "space-between",
                                  alignItems: "flex-start",
                                  gap: "16px",
                                  flexWrap: "wrap",
                                }}
                              >
                                <h3 style={{ color: "#172033", margin: 0 }}>
                                  {recommendation.issue}
                                </h3>
                                <span
                                  style={{
                                    color: priorityStyle.color,
                                    background: priorityStyle.background,
                                    border: `1px solid ${priorityStyle.border}`,
                                    borderRadius: "999px",
                                    padding: "5px 12px",
                                    fontSize: "12px",
                                    fontWeight: 700,
                                    whiteSpace: "nowrap",
                                  }}
                                >
                                  {recommendation.priority} Priority
                                </span>
                              </div>

                              <p><strong>Why it matters:</strong> {recommendation.why_it_matters}</p>
                              <p><strong>Recommended solution:</strong> {recommendation.recommended_solution}</p>
                              <p><strong>Expected benefit:</strong> {recommendation.expected_benefit}</p>
                            </article>
                          );
                        })
                      ) : (
                        <p style={{ color: "#778198" }}>
                          No recommendations were generated for this health check.
                        </p>
                      )
                    )}
                  </section>
                )}
              </>
            ) : (
              <p className="error-message">
                No project selected. Return to Dashboard and select a project
                in Project Explorer first.
              </p>
            )}

            <p style={{ marginTop: "20px", fontSize: "12px" }}>
              This check does not modify your project source files. Running
              existing tests can create or update a test report file.
            </p>
          </section>
        )}
        {/* AI Auto Bug Fixing Page */}
        {showAutoBugFix && (
          <section className="welcome">
            <h2>AI Auto Bug Fixing + Verification</h2>
            <p>
              Ask Gemini to inspect a generated project, review a proposed fix,
              and approve it before any project file is changed.
            </p>

            <div className="task-form">
              <label htmlFor="auto-bug-fix-project">Select a generated project</label>
              <select
                id="auto-bug-fix-project"
                value={selectedProject?.project_id || ""}
                onChange={(event) => {
                  const project = projects.find(
                    (item) => item.project_id === event.target.value
                  );
                  if (project) {
                    handleOpenProject(project);
                  } else {
                    setSelectedProject(null);
                    setProjectFiles([]);
                    setSelectedFile(null);
                    setRepairPreview(null);
                    setRepairError("");
                    setApplyResult(null);
                    setRepairApplied(false);
                    setRollbackResult(null);
                    setRollbackError("");
                  }
                }}
                disabled={projectsLoading || repairLoading || applyLoading}
              >
                <option value="">Choose a project</option>
                {projects.map((project) => (
                  <option key={project.project_id} value={project.project_id}>
                    {project.project_name} ({project.project_id})
                  </option>
                ))}
              </select>

              {projectsLoading && <p>Loading projects...</p>}
              {!projectsLoading && projects.length === 0 && (
                <p>No generated projects are available yet.</p>
              )}
              {selectedProject && (
                <p>
                  Selected: <strong>{selectedProject.project_name}</strong>
                </p>
              )}

              <button
                type="button"
                className="run-project-button"
                onClick={handlePrepareBugFix}
                disabled={
                  !selectedProject?.project_id ||
                  repairLoading ||
                  applyLoading ||
                  filesLoading
                }
              >
                {repairLoading ? "Inspecting Project..." : "Find Bugs & Prepare Fix"}
              </button>
            </div>

            {repairError && (
              <div className="error-message" role="alert">
                <strong>Bug-fix error:</strong> {repairError}
              </div>
            )}

            {repairPreview && (
              <section className="ai-result repair-preview">
                <h2>Repair Preview</h2>
                <p>{repairPreview.summary}</p>
                <p>
                  <strong>Files proposed for change:</strong>{" "}
                  {repairPreview.files_changed}
                </p>
                <p>
                  <strong>Repair ID:</strong> {repairPreview.repair_id}
                </p>
                <p className="approval-message">
                  Preview only. No project files have been changed.
                </p>

                {repairPreview.changes?.length > 0 ? (
                  repairPreview.changes.map((change, index) => {
                    const originalFile = projectFiles.find(
                      (file) => file.file_path === change.path
                    );
                    return (
                      <article
                        className="repair-change"
                        key={`${change.path}-${index}`}
                      >
                        <h3>{change.path}</h3>
                        {change.reason && (
                          <p><strong>Issue and fix rationale:</strong> {change.reason}</p>
                        )}
                        <div
                          style={{
                            display: "grid",
                            gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                            gap: "16px",
                          }}
                        >
                          <div>
                            <h4>Original code</h4>
                            <pre>{originalFile?.content ?? "Original file content is unavailable."}</pre>
                          </div>
                          <div>
                            <h4>Proposed code</h4>
                            <pre>{change.proposed_content}</pre>
                          </div>
                        </div>
                      </article>
                    );
                  })
                ) : (
                  <p>
                    No code changes were proposed. The project files remain unchanged.
                  </p>
                )}

                {!repairApplied && repairPreview.files_changed > 0 && (
                  <div className="repair-approval-controls">
                    <h3>Approval Required</h3>
                    <p>
                      Review every proposed file change. Applying the fix will
                      create a backup first and run existing pytest tests when available.
                    </p>
                    <button
                      type="button"
                      className="approve-button"
                      onClick={handleApplyRepair}
                      disabled={applyLoading || repairLoading}
                    >
                      {applyLoading ? "Applying and Verifying..." : "Approve & Apply Fix"}
                    </button>
                    <button
                      type="button"
                      onClick={handleCancelBugFix}
                      disabled={applyLoading}
                      style={{ marginLeft: "10px" }}
                    >
                      Cancel
                    </button>
                  </div>
                )}

                {!repairApplied && repairPreview.files_changed === 0 && (
                  <button type="button" onClick={handleCancelBugFix}>
                    Cancel
                  </button>
                )}
              </section>
            )}

            {repairApplied && applyResult && (
              <section className="ai-result project-success">
                <h2>Fix Applied</h2>
                <p><strong>Files modified:</strong> {applyResult.files_modified?.join(", ")}</p>
                <p><strong>Backup location:</strong></p>
                <pre>{applyResult.backup_location}</pre>
                <p>{applyResult.message}</p>

                <section className="card" style={{ marginTop: "18px" }}>
                  <h3>Post-repair verification</h3>
                  {applyResult.verification ? (
                    <>
                      <p
                        style={{
                          fontWeight: 700,
                          color: applyResult.verification.status === "passed"
                            ? "#16845b"
                            : applyResult.verification.status === "failed"
                            ? "#b42318"
                            : "#a64b00",
                        }}
                      >
                        {applyResult.verification.status === "passed"
                          ? "Passed"
                          : applyResult.verification.status === "failed"
                          ? "Failed"
                          : "Unavailable"}
                      </p>
                      <p>{applyResult.verification.message}</p>
                      {applyResult.verification.return_code !== null && (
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
                    <p className="error-message">
                      The backend applied the repair but did not return verification details.
                    </p>
                  )}
                </section>

                {rollbackError && (
                  <div className="error-message" role="alert">
                    <strong>Rollback error:</strong> {rollbackError}
                  </div>
                )}
                {rollbackResult && (
                  <div className="approval-message">
                    {rollbackResult.message} Backup retained at {rollbackResult.backup_location}.
                  </div>
                )}

                {applyResult.verification?.status === "failed" && !rollbackResult && (
                  <button
                    type="button"
                    className="generate-project-button"
                    onClick={handleRollbackRepair}
                    disabled={rollbackLoading || applyLoading}
                    style={{ marginTop: "16px" }}
                  >
                    {rollbackLoading ? "Rolling Back..." : "Rollback Changes"}
                  </button>
                )}
              </section>
            )}
          </section>
        )}

        {/* Dashboard */}
        {!showAutoBugFix &&
          !showProjectHealth &&
          !showSecurityScanner &&
          !showCodeReview &&
          !showUnitTesting &&
          !showCodeOptimization &&
          !showDependencyAnalyzer && (
          <>
            <section className="cards">
              <div className="card">
                <h3>Repositories</h3>
                <h2>{projects.length}</h2>
                <p>Generated projects</p>
              </div>

              <div className="card">
                <h3>Completed Tasks</h3>
                <h2>{completedTasks}</h2>
                <p>AI tasks completed this session</p>
              </div>

              <div className="card">
                <h3>Backend Status</h3>
                <h2 className={backendStatus === "healthy" ? "healthy" : ""}>
                  {backendStatus}
                </h2>
                <p>{message}</p>
              </div>
            </section>

            <section className="welcome" aria-labelledby="github-connection-title">
              <h2 id="github-connection-title">GitHub connection</h2>
              {githubAuth.loading ? (
                <p>Checking GitHub connection…</p>
              ) : githubAuth.connected ? (
                <>
                  <div className="task-form">
                    <p>Connected as <strong>{githubAuth.user?.login}</strong>.</p>
                    <button
                      type="button"
                      onClick={disconnectGithub}
                      disabled={githubDisconnecting || !githubAuth.csrfToken}
                    >
                      {githubDisconnecting ? "Disconnecting…" : "Disconnect GitHub"}
                    </button>
                  </div>

                  <div className="github-repository-panel" aria-labelledby="github-repositories-title">
                    <div className="github-repository-heading">
                      <div>
                        <h3 id="github-repositories-title">GitHub repositories</h3>
                        <p>Repositories accessible to this connected GitHub account.</p>
                      </div>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => loadGithubRepositories(githubRepositoryPage)}
                        disabled={githubRepositoriesLoading}
                      >
                        {githubRepositoriesLoading ? "Refreshing…" : "Refresh list"}
                      </button>
                    </div>

                    <div className="github-selected-repository" aria-live="polite">
                      {githubSelectionLoading ? (
                        <p>Loading saved selection…</p>
                      ) : githubSelection ? (
                        <>
                          <p><strong>Selected repository:</strong> {githubSelection.full_repository_name}</p>
                          <button
                            type="button"
                            className="secondary-button"
                            onClick={clearGithubSelection}
                            disabled={githubSelectionClearing || !githubAuth.csrfToken}
                          >
                            {githubSelectionClearing ? "Clearing…" : "Clear selection"}
                          </button>
                          <button
                            type="button"
                            onClick={() => loadGithubIssues(1)}
                            disabled={githubIssuesLoading}
                          >
                            {githubIssuesLoading ? "Loading issues…" : "Browse issues"}
                          </button>
                        </>
                      ) : (
                        <p>No GitHub repository is selected.</p>
                      )}
                    </div>

                    {githubRepositoriesLoading && githubRepositories.length === 0 ? (
                      <p role="status">Loading GitHub repositories…</p>
                    ) : githubRepositoriesError ? (
                      <p className="error-message" role="alert">{githubRepositoriesError}</p>
                    ) : githubRepositories.length === 0 ? (
                      <p className="github-repository-empty">No accessible GitHub repositories were found.</p>
                    ) : (
                      <ul className="github-repository-list">
                        {githubRepositories.map((repository) => {
                          const isSelected = githubSelection?.repository_id === repository.id;
                          return (
                            <li className="github-repository-item" key={repository.id}>
                              <div className="github-repository-details">
                                <strong>{repository.full_name}</strong>
                                <span>{repository.name}</span>
                                <div className="github-repository-meta">
                                  <span className={`github-visibility ${repository.private ? "is-private" : "is-public"}`}>
                                    {repository.private ? "Private" : "Public"}
                                  </span>
                                  <span>Owner: {repository.owner_login}</span>
                                  <span>Default branch: {repository.default_branch || "Not set"}</span>
                                  <span>Updated: {repository.updated_at ? new Date(repository.updated_at).toLocaleDateString() : "Unknown"}</span>
                                </div>
                              </div>
                              <button
                                type="button"
                                onClick={() => saveGithubSelection(repository)}
                                disabled={githubSelectionSaving || isSelected || !githubAuth.csrfToken}
                              >
                                {isSelected ? "Selected" : githubSelectionSaving ? "Saving…" : "Select repository"}
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    )}

                    <div className="github-repository-pagination">
                      <span>Page {githubRepositoryPage}</span>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => loadGithubRepositories(githubRepositoryPage - 1)}
                        disabled={githubRepositoriesLoading || githubRepositoryPage <= 1}
                      >
                        Previous
                      </button>
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => loadGithubRepositories(githubRepositoryPage + 1)}
                        disabled={githubRepositoriesLoading || !githubRepositoriesHasNext}
                      >
                        Next
                      </button>
                    </div>
                    {githubIssuesError && <p className="error-message" role="alert">{githubIssuesError}</p>}
                    {githubIssuesBrowsed && (
                      <div className="github-issue-workflow">
                        <div className="github-repository-heading">
                          <div>
                            <h3>Repository issues</h3>
                            <p>Select an issue to review it and request an implementation plan.</p>
                          </div>
                        </div>
                        {githubIssuesLoading ? (
                          <p role="status">Loading issues…</p>
                        ) : githubIssues.length === 0 ? (
                          <p className="github-repository-empty">No issues were found on this page.</p>
                        ) : (
                          <ul className="github-issue-list">
                            {githubIssues.map((issue) => (
                              <li key={issue.issue_number} className="github-issue-item">
                                <div>
                                  <strong>#{issue.issue_number} {issue.title}</strong>
                                  <p>{issue.description || "No description provided."}</p>
                                  <span>{issue.state} · {issue.author_login || "Unknown author"} · {issue.labels.join(", ") || "No labels"}</span>
                                </div>
                                <button type="button" className="secondary-button"
                                  onClick={() => loadGithubIssueDetails(issue.issue_number)}
                                  disabled={githubIssueDetailsLoading}>
                                  {githubIssueDetailsLoading && githubIssueDetails?.issue_number === issue.issue_number ? "Loading…" : "Select issue"}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                        <div className="github-repository-pagination">
                          <span>Issue page {githubIssuePage}</span>
                          <button type="button" className="secondary-button"
                            onClick={() => loadGithubIssues(githubIssuePage - 1)}
                            disabled={githubIssuesLoading || githubIssuePage <= 1}>Previous</button>
                          <button type="button" className="secondary-button"
                            onClick={() => loadGithubIssues(githubIssuePage + 1)}
                            disabled={githubIssuesLoading || !githubIssuesHasNext}>Next</button>
                        </div>
                        {githubIssueDetailsLoading && <p role="status">Loading selected issue…</p>}
                        {githubIssueDetails && (
                          <article className="github-issue-detail">
                            <h4>#{githubIssueDetails.issue_number} {githubIssueDetails.title}</h4>
                            <p>{githubIssueDetails.description || "No description provided."}</p>
                            <a href={githubIssueDetails.html_url} target="_blank" rel="noreferrer">View issue on GitHub</a>
                            <button type="button" onClick={analyzeGithubIssue}
                              disabled={githubIssuePlanLoading || !githubAuth.csrfToken}>
                              {githubIssuePlanLoading ? "Building plan…" : "Start AI analysis"}
                            </button>
                          </article>
                        )}
                        {githubIssuePlanError && <p className="error-message" role="alert">{githubIssuePlanError}</p>}
                        {githubIssuePlan && (
                          <section className="github-issue-plan" aria-labelledby="github-issue-plan-title">
                            <div className="github-repository-heading">
                              <h3 id="github-issue-plan-title">Implementation plan</h3>
                              <strong className="github-plan-status">{githubIssuePlan.status}</strong>
                            </div>
                            <p><strong>Problem and outcome:</strong> {githubIssuePlan.plan.problem_and_expected_outcome}</p>
                            <h4>Issue understanding</h4>
                            <p>{githubIssuePlan.plan.issue_analysis.problem_summary}</p>
                            <p><strong>Objective:</strong> {githubIssuePlan.plan.issue_analysis.main_objective}</p>
                            <h4>Requirements and expected behavior</h4>
                            <ul>{githubIssuePlan.plan.issue_analysis.functional_requirements.map((item, index) => <li key={`requirement-${index}`}>{item.statement} <em>(issue evidence: “{item.evidence_quote}”)</em></li>)}</ul>
                            <ul>{githubIssuePlan.plan.issue_analysis.expected_behavior.map((item, index) => <li key={`behavior-${index}`}>{item.statement} <em>({item.certainty})</em></li>)}</ul>
                            {githubIssuePlan.plan.issue_analysis.constraints.length > 0 && (
                              <><h4>Constraints</h4><ul>{githubIssuePlan.plan.issue_analysis.constraints.map((item, index) => <li key={`constraint-${index}`}>{item.statement}</li>)}</ul></>
                            )}
                            <h4>Potentially affected files</h4>
                            {githubIssuePlan.plan.potentially_affected_files.length ? (
                              <ul>{githubIssuePlan.plan.potentially_affected_files.map((file) => (
                                <li key={file.path}><code>{file.path}</code> — {file.reasoning} <em>(structural inference)</em></li>
                              ))}</ul>
                            ) : <p>No likely file paths could be identified from repository structure.</p>}
                            <h4>Implementation steps</h4>
                            <ol>{githubIssuePlan.plan.implementation_steps.map((step) => (
                              <li key={step.order}>{step.action}{step.depends_on.length > 0 ? ` (after steps ${step.depends_on.join(", ")})` : ""}</li>
                            ))}</ol>
                            <h4>Suggested tests</h4>
                            <ul>{githubIssuePlan.plan.suggested_tests.map((item, index) => <li key={index}>{item}</li>)}</ul>
                            <h4>Risks and edge cases</h4>
                            <ul>{githubIssuePlan.plan.risks_and_edge_cases.map((item, index) => <li key={index}>{item}</li>)}</ul>
                            <h4>Acceptance criteria and uncertainties</h4>
                            <ul>{githubIssuePlan.plan.acceptance_criteria.map((item, index) => <li key={`accept-${index}`}>{item}</li>)}</ul>
                            <ul>{githubIssuePlan.plan.uncertainties_or_questions.map((item, index) => <li key={`uncertain-${index}`}>{item}</li>)}</ul>
                            <p className="github-plan-limit">Repository source files were not inspected. File suggestions use paths and structure only.</p>
                            {githubIssuePlan.status === "Awaiting approval" && (
                              <div className="github-plan-actions">
                                <button type="button" onClick={() => decideGithubIssuePlan("approve")}>Approve plan</button>
                                <button type="button" className="secondary-button" onClick={() => decideGithubIssuePlan("reject")}>Reject plan</button>
                              </div>
                            )}
                            {githubIssuePlan.status === "Approved" && (
                              <section className="github-code-generation" aria-label="Generate and apply local code changes">
                                <h4>Plan approved · code changes require separate approval</h4>
                                {!githubCodeChanges && <>
                                  <p>Select up to five existing files from the approved plan. Source is fetched at the analyzed commit.</p>
                                  <div className="github-code-paths">{githubIssuePlan.plan.potentially_affected_files.map((file) => (
                                    <label key={file.path}><input type="checkbox" checked={githubCodePaths.includes(file.path)}
                                      disabled={githubCodeLoading || (!githubCodePaths.includes(file.path) && githubCodePaths.length >= 5)}
                                      onChange={(event) => setGithubCodePaths((current) => event.target.checked ? [...current, file.path] : current.filter((path) => path !== file.path))} /> <code>{file.path}</code></label>
                                  ))}</div>
                                  <label>New paths explicitly named in the approved plan (comma separated)
                                    <input type="text" value={githubCreatePathText} disabled={githubCodeLoading}
                                      onChange={(event) => setGithubCreatePathText(event.target.value)} placeholder="src/new_module.py" />
                                  </label>
                                  <button type="button" disabled={githubCodeLoading || (githubCodePaths.length === 0 && !githubCreatePathText.trim())} onClick={generateGithubCode}>{githubCodeLoading ? "Generating preview…" : "Generate code preview"}</button>
                                </>}
                                {githubCodeChanges && <>
                                  <p>Code change status: <strong>{githubCodeChanges.status}</strong>. Applying affects only this dedicated local workspace; no GitHub files are changed.</p>
                                  {githubCodeChanges.changes.map((change) => <article key={change.path} className="github-code-preview">
                                    <h5><code>{change.path}</code> ({change.change_type})</h5>
                                    <p>{change.explanation}</p>
                                    <p>Implementation step {change.plan_step}</p>
                                    <details><summary>Original content</summary><pre>{change.original_content ?? "(new file)"}</pre></details>
                                    <details open><summary>Proposed content</summary><pre>{change.proposed_content}</pre></details>
                                  </article>)}
                                  {githubCodeChanges.status === "Awaiting code approval" && <div className="github-plan-actions">
                                    <button type="button" disabled={githubCodeLoading} onClick={() => decideGithubCode("approve")}>Approve code changes</button>
                                    <button type="button" className="secondary-button" disabled={githubCodeLoading} onClick={() => decideGithubCode("reject")}>Reject code changes</button>
                                  </div>}
                                  {githubCodeChanges.status === "Approved" && <button type="button" disabled={githubCodeLoading} onClick={applyGithubCode}>{githubCodeLoading ? "Applying…" : "Apply approved changes to local workspace"}</button>}
                                  {githubCodeChanges.status === "Applied" && <p role="status">Applied to the isolated local workspace. Backups are stored alongside the preview.</p>}
                                </>}
                              </section>
                            )}
                          </section>
                        )}
                      </div>
                    )}
                    {githubSelectionError && <p className="error-message" role="alert">{githubSelectionError}</p>}
                    {githubSelectionNotice && <p className="github-selection-success" role="status">{githubSelectionNotice}</p>}
                  </div>
                </>
              ) : (
                <div className="task-form">
                  <p>Connect GitHub to authorize DevPilot AI.</p>
                  <button
                    type="button"
                    onClick={() => window.location.assign(`${API_URL}/auth/github/login`)}
                  >
                    Connect GitHub
                  </button>
                </div>
              )}
              {githubAuth.error && <p className="error-message" role="alert">{githubAuth.error}</p>}
              {githubAuth.notice && <p role="status">{githubAuth.notice}</p>}
            </section>

            {/* AI Planner */}
            <section className="welcome">
              <h2>Your AI engineering workspace</h2>

              <p>
                Describe your software development task. DevPilot AI will plan,
                analyze and generate your solution.
              </p>

              <div className="task-form">
                <label htmlFor="task">Describe your coding task</label>

                <textarea
                  id="task"
                  value={task}
                  onChange={handleTaskChange}
                  placeholder="Example: Build a student management system using Python and MySQL..."
                  rows="5"
                  disabled={planning || loading || projectGenerating}
                />

                <button
                  type="button"
                  onClick={handlePlanSubmit}
                  disabled={
                    planning || loading || projectGenerating || !task.trim()
                  }
                >
                  {planning ? "Creating development plan..." : "1. Plan with AI"}
                </button>
              </div>

              {taskError && (
                <div className="error-message">
                  <strong>Error:</strong> {taskError}
                </div>
              )}

              {plan && (
                <section className="ai-result planner-result">
                  <h2>AI Development Plan</h2>
                  <pre>{plan}</pre>

                  {!approved ? (
                    <button
                      type="button"
                      className="approve-button"
                      onClick={handleApprovePlan}
                    >
                      Approve Development Plan
                    </button>
                  ) : (
                    <p className="approval-message">
                      Plan approved! You can now generate code or a complete
                      project.
                    </p>
                  )}
                </section>
              )}

              {approved && (
                <section className="code-generation">
                  <h2>Ready to Build</h2>

                  <p>
                    Your development plan has been approved. Choose whether to
                    generate a code response or create a complete multi-file
                    project.
                  </p>

                  <button
                    type="button"
                    onClick={handleCodeSubmit}
                    disabled={loading || projectGenerating}
                  >
                    {loading ? "Generating code..." : "2. Generate Code with AI"}
                  </button>

                  <button
                    type="button"
                    className="generate-project-button"
                    onClick={handleGenerateProject}
                    disabled={projectGenerating || loading}
                  >
                    {projectGenerating
                      ? "Generating Project Files..."
                      : "3. Generate Complete Project"}
                  </button>
                </section>
              )}

              {aiResponse && (
                <section className="ai-result">
                  <h2>AI Generated Solution</h2>
                  <pre>{aiResponse}</pre>
                </section>
              )}

              {generatedProject && (
                <section className="ai-result project-success">
                  <h2>Project Generated Successfully!</h2>
                  <p>
                    <strong>Project:</strong> {generatedProject.project_name}
                  </p>
                  <p>
                    <strong>Files created:</strong> {generatedProject.total_files}
                  </p>
                  <p>
                    <strong>Project ID:</strong> {generatedProject.project_id}
                  </p>
                  <p>
                    Your new project is now available in Project Explorer below.
                  </p>
                </section>
              )}
            </section>

            {/* Project Explorer */}
            <section className="project-explorer">
              <div className="explorer-header">
                <div>
                  <h2>Project Explorer</h2>
                  <p>View your AI-generated projects and source code.</p>
                </div>

                <button
                  type="button"
                  onClick={loadProjects}
                  disabled={projectsLoading}
                >
                  {projectsLoading ? "Refreshing..." : "Refresh Projects"}
                </button>
              </div>

              {projectsError && (
                <div className="error-message">
                  <strong>Error:</strong> {projectsError}
                </div>
              )}

              <div className="explorer-layout">
                <div className="project-list">
                  <h3>Generated Projects</h3>

                  {projectsLoading && <p>Loading projects...</p>}

                  {!projectsLoading && projects.length === 0 && (
                    <p>No generated projects found.</p>
                  )}

                  {projects.map((project) => (
                    <button
                      type="button"
                      key={project.project_id}
                      className={`project-item ${
                        selectedProject?.project_id === project.project_id
                          ? "selected"
                          : ""
                      }`}
                      onClick={() => handleOpenProject(project)}
                    >
                      <strong>{project.project_name}</strong>
                      <span>{project.files_count} files</span>
                      <small>ID: {project.project_id}</small>
                    </button>
                  ))}
                </div>

                <div className="file-panel">
                  <h3>
                    {selectedProject
                      ? selectedProject.project_name
                      : "Project Files"}
                  </h3>

                  {!selectedProject && (
                    <p>Select a project to view its files.</p>
                  )}

                  {filesLoading && <p>Loading project files...</p>}

                  {filesError && (
                    <div className="error-message">{filesError}</div>
                  )}

                  {selectedProject && !filesLoading && !filesError && (
                    <>
                      <div className="file-list">
                        {projectFiles.map((file) => (
                          <button
                            type="button"
                            key={file.file_path}
                            className={`file-item ${
                              selectedFile?.file_path === file.file_path
                                ? "selected"
                                : ""
                            }`}
                            onClick={() => setSelectedFile(file)}
                          >
                            <span>📄</span>
                            {file.file_path}
                          </button>
                        ))}

                        {projectFiles.length === 0 && (
                          <p>No readable files found.</p>
                        )}
                      </div>

                      <div className="run-project-controls">
                        <h3>Program Input</h3>

                        <p>
                          Enter the values your Python program needs, one value
                          per line.
                        </p>

                        <textarea
                          className="run-input"
                          value={runInput}
                          onChange={(event) => setRunInput(event.target.value)}
                          placeholder={"Example:\n1\n101\nNikhil\n20\n5"}
                          rows={6}
                          disabled={runLoading}
                        />

                        <button
                          type="button"
                          className="run-project-button"
                          onClick={handleRunProject}
                          disabled={runLoading || filesLoading}
                        >
                          {runLoading ? "Running Project..." : "▶ Run Project"}
                        </button>

                        <p className="run-security-note">
                          Only run code you trust. It executes with your Windows
                          account permissions.
                        </p>
                      </div>
                    </>
                  )}
                </div>
              </div>

              {runError && (
                <div className="error-message run-error">
                  <strong>Run error:</strong> {runError}
                </div>
              )}

              {runResult && (
                <section className="run-output">
                  <div className="run-output-header">
                    <h3>Execution Output</h3>

                    <span>
                      {runResult.timed_out
                        ? "Timed out"
                        : runResult.return_code === 0
                        ? "Completed"
                        : "Exited with errors"}
                    </span>
                  </div>

                  <p>
                    <strong>Exit code:</strong>{" "}
                    {runResult.return_code ?? "Not available"}
                  </p>

                  {runResult.stdout && (
                    <>
                      <h4>Program Output</h4>
                      <pre>{runResult.stdout}</pre>
                    </>
                  )}

                  {runResult.stderr && (
                    <>
                      <h4>Errors / Warnings</h4>
                      <pre>{runResult.stderr}</pre>
                    </>
                  )}

                  {!runResult.stdout && !runResult.stderr && (
                    <p>No output was produced by the program.</p>
                  )}

                  {runResult.message && <p>{runResult.message}</p>}

                  <div className="ai-debugger-controls">
                    <h3>AI Error Assistance</h3>

                    <p>
                      {hasExecutionError
                        ? "An execution error was detected. DevPilot AI can analyze or prepare a repair."
                        : "Your project executed successfully. Run a project with an error to enable AI debugging and automatic repair."}
                    </p>

                    <button
                      type="button"
                      className="debug-project-button"
                      onClick={handleDebugProject}
                      disabled={
                        !hasExecutionError ||
                        debugLoading ||
                        repairLoading ||
                        applyLoading
                      }
                    >
                      {debugLoading
                        ? "Analyzing Error..."
                        : "Debug with DevPilot AI"}
                    </button>

                    <button
                      type="button"
                      className="generate-project-button"
                      onClick={handlePrepareRepair}
                      disabled={
                        !hasExecutionError ||
                        repairLoading ||
                        debugLoading ||
                        applyLoading
                      }
                    >
                      {repairLoading
                        ? "Preparing AI Repair..."
                        : "🛠 Fix with AI"}
                    </button>

                    <p>
                      Proposed changes will not be applied without your
                      approval.
                    </p>
                  </div>

                  {debugError && (
                    <div className="error-message">
                      <strong>Debugger error:</strong> {debugError}
                    </div>
                  )}

                  {debugResult && (
                    <section className="ai-result debugger-result">
                      <h3>AI Debugger Analysis</h3>
                      <pre>{debugResult}</pre>
                      <p>
                        The debugger provides suggestions only. It has not
                        modified your project files.
                      </p>
                    </section>
                  )}

                  {repairError && (
                    <div className="error-message">
                      <strong>Repair error:</strong> {repairError}
                    </div>
                  )}

                  {repairPreview && (
                    <section className="ai-result repair-preview">
                      <h2>AI Repair Preview</h2>

                      <p>
                        <strong>Summary:</strong> {repairPreview.summary}
                      </p>

                      <p>
                        <strong>Project ID:</strong> {repairPreview.project_id}
                      </p>

                      <p>
                        <strong>Files proposed for change:</strong>{" "}
                        {repairPreview.files_changed}
                      </p>

                      <p>
                        <strong>Repair ID:</strong> {repairPreview.repair_id}
                      </p>

                      {repairPreview.files_modified === false && (
                        <p className="approval-message">
                          Preview only. Your original project files have not
                          been changed.
                        </p>
                      )}

                      {repairPreview.changes?.length > 0 ? (
                        repairPreview.changes.map((change, index) => {
                          const originalFile = projectFiles.find(
                            (file) => file.file_path === change.path
                          );

                          return (
                            <div
                              className="repair-change"
                              key={`${change.path}-${index}`}
                            >
                              <h3>{change.path}</h3>

                              <p>
                                <strong>Reason:</strong> {change.reason}
                              </p>

                              <h4>Original Code</h4>
                              <pre>
                                {originalFile?.content ??
                                  "Original code is not currently available in the explorer."}
                              </pre>

                              <h4>Proposed Corrected Code</h4>
                              <pre>{change.proposed_content}</pre>
                            </div>
                          );
                        })
                      ) : (
                        <p>
                          Gemini did not propose any file changes. No files can
                          be applied from this preview.
                        </p>
                      )}

                      {repairPreview.files_changed > 0 && !repairApplied && (
                        <div className="repair-approval-controls">
                          <h3>Approval Required</h3>

                          <p>
                            Review every proposed change carefully. Applying
                            the repair will replace the selected files. Original
                            files are backed up by the backend.
                          </p>

                          <button
                            type="button"
                            className="approve-button"
                            onClick={handleApplyRepair}
                            disabled={applyLoading || repairLoading}
                          >
                            {applyLoading
                              ? "Applying Approved Repair..."
                              : "Approve & Apply Repair"}
                          </button>
                        </div>
                      )}

                      {repairPreview.files_changed === 0 && (
                        <p className="error-message">
                          No changes were proposed. Ask the AI debugger to
                          analyze the problem or inspect the source code
                          manually.
                        </p>
                      )}
                    </section>
                  )}

                  {repairApplied && applyResult && (
                    <section className="ai-result project-success">
                      <h2>AI Repair Applied Successfully!</h2>

                      <p>
                        <strong>Status:</strong> {applyResult.status}
                      </p>

                      <p>
                        <strong>Files modified:</strong>{" "}
                        {applyResult.files_modified?.join(", ")}
                      </p>

                      <p>
                        <strong>Backup location:</strong>
                      </p>

                      <pre>{applyResult.backup_location}</pre>

                      <p>{applyResult.message}</p>

                      <button
                        type="button"
                        className="run-project-button"
                        onClick={handleRunProject}
                        disabled={runLoading || applyLoading}
                      >
                        {runLoading
                          ? "Running Again..."
                          : "▶ Run Again & Verify Repair"}
                      </button>
                    </section>
                  )}
                </section>
              )}

              {selectedFile && (
                <div className="code-viewer">
                  <div className="code-viewer-header">
                    <h3>{selectedFile.file_name}</h3>
                    <span>{selectedFile.file_path}</span>
                  </div>

                  <pre>
                    <code>{selectedFile.content}</code>
                  </pre>
                </div>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}

export default App;










