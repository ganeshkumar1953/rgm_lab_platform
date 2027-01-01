import { useEffect, useState } from "react";
import Editor, { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/editor/editor.worker?worker";
import {
  TOKEN_KEY,
  fetchExperiment,
  fetchJobStatus,
  fetchStudentDraft,
  saveStudentDraft,
  startRunJob,
  submitExperiment,
} from "./api.js";
import useAutoRefresh from "./useAutoRefresh.js";

// Bundle Monaco locally with Vite so it works without external CDN access
self.MonacoEnvironment = {
  getWorker() {
    return new editorWorker();
  },
};
loader.config({ monaco });

const DEFAULT_CODE = `# Write your Python solution here\n`;

const STATUS_LABELS = {
  not_started: "Not Started",
  submitted: "Submitted",
  approved: "Approved",
  changes_requested: "Changes Requested",
};

// TODO: Connect to backend dataset endpoints once exposed in api.js
const SAMPLE_DATASETS = [
  {
    name: "student_scores.csv",
    meta: "Sample CSV · Read-only mount",
    preview: "study_hours,exam_score\n1.5,42.0\n3.0,58.5\n5.2,76.0",
  },
];

function formatDate(isoString) {
  if (!isoString) return "";
  const normalized = isoString.endsWith("Z") ? isoString : `${isoString}Z`;
  return new Date(normalized).toLocaleString();
}

export default function LabPage({ user, experiment, onBack, onLogout }) {
  const initialSub = experiment.my_submission;

  const [code, setCode] = useState(initialSub?.code ?? DEFAULT_CODE);
  const [resultText, setResultText] = useState(initialSub?.result ?? "");
  const [submission, setSubmission] = useState(initialSub);
  const [lastPassedCode, setLastPassedCode] = useState(
    initialSub && initialSub.exit_code === 0 ? initialSub.code : null
  );
  const [leftTab, setLeftTab] = useState("problem"); // "problem" | "datasets" | "feedback"
  const [editorFontSize, setEditorFontSize] = useState(14);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [selectedDatasetPreview, setSelectedDatasetPreview] = useState(null);
  const [copiedPath, setCopiedPath] = useState("");
  const [draftStatus, setDraftStatus] = useState("");
  const [draftLoaded, setDraftLoaded] = useState(false);
  const [running, setRunning] = useState(false);
  const [runStatusText, setRunStatusText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [output, setOutput] = useState(
    initialSub
      ? {
          stdout: initialSub.output,
          stderr: initialSub.stderr,
          exit_code: initialSub.exit_code,
        }
      : null
  );
  const [requestError, setRequestError] = useState("");
  const [toast, setToast] = useState(null);

  const currentStatus = submission?.status ?? "not_started";
  const isApproved = currentStatus === "approved";

  // Load saved private draft on mount (when submission is not approved/locked)
  useEffect(() => {
    let active = true;
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token || isApproved) {
      setDraftLoaded(true);
      return;
    }
    fetchStudentDraft(token, experiment.id)
      .then((draft) => {
        if (!active || !draft) return;
        if (draft.code) setCode(draft.code);
        if (draft.result) setResultText(draft.result);
        if (draft.last_run_exit_code === 0 && draft.code) {
          setLastPassedCode(draft.code);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (active) setDraftLoaded(true);
      });
    return () => {
      active = false;
    };
  }, [experiment.id, isApproved]);

  // Debounced autosave of code and result (disabled when approved)
  useEffect(() => {
    if (!draftLoaded || isApproved) return;
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setDraftStatus("Saving...");
    const timer = setTimeout(() => {
      saveStudentDraft(token, experiment.id, code, resultText)
        .then(() => setDraftStatus("Saved"))
        .catch(() => setDraftStatus("Autosave failed"));
    }, 1200);
    return () => clearTimeout(timer);
  }, [code, resultText, draftLoaded, isApproved, experiment.id]);

  // Auto-refresh submission status/comment every 5s without touching editor code or result
  useAutoRefresh(async () => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    const detail = await fetchExperiment(token, experiment.id);
    if (detail?.my_submission) {
      setSubmission(detail.my_submission);
    }
  }, 5000, true);

  // Auto-hide toast notification after 4 seconds
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  async function handleRun() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setRequestError("Session expired. Please log in again.");
      return;
    }

    setRunning(true);
    setRunStatusText("Queued...");
    setRequestError("");
    setOutput(null);

    try {
      let job = await startRunJob(token, "python", code, experiment.id);
      while (job.status === "queued" || job.status === "running") {
        if (job.status === "queued") {
          setRunStatusText(
            job.queue_position ? `Queued (position ${job.queue_position})...` : "Queued..."
          );
        } else {
          setRunStatusText("Running...");
        }
        await new Promise((resolve) => setTimeout(resolve, 250));
        job = await fetchJobStatus(token, job.job_id);
      }

      if (job.status === "completed" && job.result) {
        setOutput(job.result);
        if (job.result.exit_code === 0) {
          setLastPassedCode(code);
        } else {
          setLastPassedCode(null);
        }
      } else {
        setLastPassedCode(null);
        setRequestError(job.error || "Code execution failed.");
      }
    } catch (err) {
      setLastPassedCode(null);
      setRequestError(err.message);
    } finally {
      setRunning(false);
      setRunStatusText("");
    }
  }

  async function handleSubmit() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setToast({ type: "error", message: "Session expired. Please log in again." });
      return;
    }
    if (isApproved) {
      setToast({ type: "error", message: "Approved submission is locked." });
      return;
    }
    if (!code.trim()) {
      setToast({ type: "error", message: "Please write your Python code before submitting." });
      return;
    }
    if (lastPassedCode !== code) {
      setToast({
        type: "error",
        message: "Run your current code without errors before submitting.",
      });
      return;
    }
    if (!resultText.trim()) {
      setToast({ type: "error", message: "Please write your result before submitting." });
      return;
    }

    const isResubmit = Boolean(submission);
    setSubmitting(true);
    setRequestError("");
    setToast(null);

    try {
      const saved = await submitExperiment(token, experiment.id, code, resultText);
      setSubmission(saved);
      setOutput({
        stdout: saved.output,
        stderr: saved.stderr,
        exit_code: saved.exit_code,
      });
      setToast({
        type: "success",
        message: isResubmit
          ? "Resubmitted successfully! Output was generated by the server."
          : "Submitted successfully! Output was generated by the server.",
      });
    } catch (err) {
      setToast({ type: "error", message: err.message });
    } finally {
      setSubmitting(false);
    }
  }

  function handleCopyDatasetPath(name) {
    const path = `datasets/${name}`;
    navigator.clipboard?.writeText(path).catch(() => {});
    setCopiedPath(name);
    setTimeout(() => setCopiedPath(""), 1800);
  }

  const busy = running || submitting;

  return (
    <div className="lab-page lab-themed">
      {toast && (
        <div
          className={`toast toast-${toast.type}`}
          role={toast.type === "error" ? "alert" : "status"}
          aria-live="polite"
        >
          {toast.message}
        </div>
      )}

      <header className="lab-header">
        <div className="lab-brand">
          <img
            src="/cse_logo.png"
            alt="Dept. of CSE"
            style={{ width: 28, height: 28, objectFit: "contain" }}
          />
          <button type="button" className="back-btn" onClick={onBack}>
            <span
              className="material-symbols-outlined"
              style={{ fontSize: 16, verticalAlign: "text-bottom", marginRight: 4 }}
            >
              arrow_back
            </span>
            Back to Labs
          </button>
          <span className="lab-title">
            Exp {String(experiment.number).padStart(2, "0")} · {experiment.title}
          </span>
          {experiment.experiment_date && (
            <span className="muted-sm">Date: {experiment.experiment_date}</span>
          )}
        </div>

        <div className="header-right">
          <span className="lab-user">
            {user.name} <span className="role-badge">{user.role}</span>
          </span>
          <button type="button" className="header-logout-btn" onClick={onLogout}>
            Logout
          </button>
        </div>
      </header>

      <main className="lab-split">
        {!isFullscreen && (
          <aside className="details-panel">
            <div className="st-ide-tabs" role="tablist" aria-label="Workspace panels">
              <button
                type="button"
                role="tab"
                aria-selected={leftTab === "problem"}
                className={`st-ide-tab ${leftTab === "problem" ? "st-ide-tab-active" : ""}`}
                onClick={() => setLeftTab("problem")}
              >
                Problem Statement
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={leftTab === "datasets"}
                className={`st-ide-tab ${leftTab === "datasets" ? "st-ide-tab-active" : ""}`}
                onClick={() => setLeftTab("datasets")}
              >
                Datasets
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={leftTab === "feedback"}
                className={`st-ide-tab ${leftTab === "feedback" ? "st-ide-tab-active" : ""}`}
                onClick={() => setLeftTab("feedback")}
              >
                Submissions / Feedback
              </button>
            </div>

            {leftTab === "problem" && (
              <>
                <div className="details-status-row">
                  <span className={`status-badge status-${currentStatus}`}>
                    {STATUS_LABELS[currentStatus]}
                  </span>
                  {submission?.submitted_at && (
                    <span className="muted-sm">
                      Saved: {formatDate(submission.submitted_at)}
                    </span>
                  )}
                </div>

                {submission?.faculty_comment && (
                  <div className="comment-box">
                    <div className="comment-label">Faculty Comment</div>
                    <p className="comment-text">{submission.faculty_comment}</p>
                  </div>
                )}

                <div className="detail-block">
                  <h3>Aim</h3>
                  <p>{experiment.aim}</p>
                </div>

                <div className="detail-block">
                  <h3>Description</h3>
                  <pre className="detail-pre">{experiment.description}</pre>
                </div>

                {experiment.algorithm && (
                  <div className="detail-block">
                    <h3>Algorithm</h3>
                    <pre className="detail-pre">{experiment.algorithm}</pre>
                  </div>
                )}

                <div className="detail-block">
                  <h3>Sandbox Constraints</h3>
                  <p className="muted-sm">
                    Python 3.13 · No network · 512 MB memory limit · 15s timeout
                  </p>
                </div>
              </>
            )}

            {leftTab === "datasets" && (
              <div className="st-page-stack" style={{ gap: 12 }}>
                <div className="detail-block">
                  <h3>Datasets</h3>
                  <p className="muted-sm">
                    Read-only dataset helper. Connect backend dataset APIs in api.js to list
                    experiment-specific uploaded files.
                  </p>
                </div>

                {SAMPLE_DATASETS.map((ds) => (
                  <div key={ds.name} className="comment-box">
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 8,
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 700 }}>{ds.name}</div>
                        <div className="muted-sm">{ds.meta}</div>
                      </div>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="back-btn"
                          onClick={() =>
                            setSelectedDatasetPreview(
                              selectedDatasetPreview === ds.name ? null : ds.name
                            )
                          }
                        >
                          Preview
                        </button>
                        <button
                          type="button"
                          className="back-btn"
                          onClick={() => handleCopyDatasetPath(ds.name)}
                        >
                          {copiedPath === ds.name ? "Copied" : "Copy Path"}
                        </button>
                      </div>
                    </div>
                    {selectedDatasetPreview === ds.name && (
                      <pre className="detail-pre" style={{ marginTop: 8 }}>
                        {ds.preview}
                      </pre>
                    )}
                  </div>
                ))}
              </div>
            )}

            {leftTab === "feedback" && (
              <div className="st-page-stack" style={{ gap: 12 }}>
                <div className="details-status-row">
                  <span className={`status-badge status-${currentStatus}`}>
                    {STATUS_LABELS[currentStatus]}
                  </span>
                  {submission?.submitted_at && (
                    <span className="muted-sm">
                      {formatDate(submission.submitted_at)}
                    </span>
                  )}
                </div>

                {submission?.marks !== null && submission?.marks !== undefined && (
                  <div className="detail-block">
                    <h3>Marks</h3>
                    <p>
                      <strong>{submission.marks}</strong>
                    </p>
                  </div>
                )}

                <div className="comment-box">
                  <div className="comment-label">Overall Faculty Remarks</div>
                  <p className="comment-text">
                    {submission?.faculty_comment || "No faculty remarks yet."}
                  </p>
                </div>
              </div>
            )}
          </aside>
        )}

        <section
          className="workspace-panel"
          style={isFullscreen ? { gridColumn: "1 / -1" } : undefined}
        >
          <div className="lab-toolbar">
            <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
              <select
                aria-label="Select programming language"
                className="lang-label"
                defaultValue="python"
                style={{ cursor: "pointer" }}
              >
                <option value="python">Python 3.13 · ML</option>
                <option value="c" disabled>
                  C (Coming Soon)
                </option>
                <option value="java" disabled>
                  Java (Coming Soon)
                </option>
              </select>

              {isApproved ? (
                <span className="muted-sm">Approved &amp; Locked</span>
              ) : (
                draftStatus && (
                  <span className="muted-sm" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                    <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                      cloud_done
                    </span>
                    {draftStatus}
                  </span>
                )
              )}

              <button
                type="button"
                className="back-btn"
                onClick={() => setEditorFontSize((s) => Math.max(11, s - 1))}
                title="Decrease editor font size"
              >
                A-
              </button>
              <button
                type="button"
                className="back-btn"
                onClick={() => setEditorFontSize((s) => Math.min(22, s + 1))}
                title="Increase editor font size"
              >
                A+
              </button>
              <button
                type="button"
                className="back-btn"
                onClick={() => setIsFullscreen((v) => !v)}
                title={isFullscreen ? "Exit fullscreen editor" : "Expand editor"}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                  {isFullscreen ? "fullscreen_exit" : "fullscreen"}
                </span>
              </button>
            </div>

            <div className="toolbar-actions">
              <button
                type="button"
                className="run-btn"
                onClick={handleRun}
                disabled={busy || isApproved}
              >
                <span
                  className="material-symbols-outlined"
                  style={{ fontSize: 17, verticalAlign: "text-bottom", marginRight: 4 }}
                >
                  play_arrow
                </span>
                {running ? runStatusText || "Running..." : "Run"}
              </button>
              <button
                type="button"
                className="submit-btn"
                onClick={handleSubmit}
                disabled={busy || isApproved}
              >
                <span
                  className="material-symbols-outlined"
                  style={{ fontSize: 17, verticalAlign: "text-bottom", marginRight: 4 }}
                >
                  upload
                </span>
                {isApproved
                  ? "Approved & Locked"
                  : submitting
                    ? "Submitting..."
                    : submission
                      ? "Resubmit"
                      : "Submit"}
              </button>
            </div>
          </div>

          <div className="editor-container">
            <Editor
              height="340px"
              defaultLanguage="python"
              theme="vs-dark"
              value={code}
              onChange={(value) => {
                if (!isApproved) setCode(value ?? "");
              }}
              options={{
                fontSize: editorFontSize,
                minimap: { enabled: false },
                scrollBeyondLastLine: false,
                automaticLayout: true,
                readOnly: isApproved,
              }}
            />
          </div>

          <section className="output-panel">
            <div className="output-header">
              <span>Output</span>
              {output !== null && !busy && (
                <span className="exit-code">Exit code: {output.exit_code}</span>
              )}
            </div>

            <div className="output-body">
              {running && <div className="output-status">{runStatusText || "Running..."}</div>}
              {submitting && (
                <div className="output-status">
                  Running on server and saving submission...
                </div>
              )}

              {!busy && requestError && (
                <pre className="output-error">{requestError}</pre>
              )}

              {!busy && !requestError && output === null && (
                <div className="output-status">
                  Click Run to test your code, then write your Result and Submit.
                </div>
              )}

              {!busy && output !== null && (
                <>
                  {output.stdout && (
                    <pre className="output-stdout">{output.stdout}</pre>
                  )}
                  {output.stderr && (
                    <pre className="output-error">{output.stderr}</pre>
                  )}
                  {!output.stdout && !output.stderr && (
                    <div className="output-status">(No output)</div>
                  )}
                </>
              )}
            </div>
          </section>

          <div className="result-panel">
            <label htmlFor="result-input" className="result-label">
              Result / Conclusion
            </label>
            <textarea
              id="result-input"
              className="dark-textarea"
              rows={3}
              value={resultText}
              onChange={(e) => setResultText(e.target.value)}
              readOnly={isApproved}
              placeholder="Write your observed result and conclusion here..."
            />
          </div>
        </section>
      </main>
    </div>
  );
}
