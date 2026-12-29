import { useEffect, useState } from "react";
import {
  TOKEN_KEY,
  createExperiment,
  fetchExperiments,
  fetchSubmissions,
  reviewSubmission,
  updateExperimentDate,
} from "./api.js";

const STATUS_LABELS = {
  submitted: "Submitted",
  approved: "Approved",
  changes_requested: "Changes Requested",
};

function formatDate(isoString) {
  if (!isoString) return "";
  const normalized = isoString.endsWith("Z") ? isoString : `${isoString}Z`;
  return new Date(normalized).toLocaleString();
}

export default function FacultyPage({ user, onLogout }) {
  const [tab, setTab] = useState("experiments"); // "experiments" | "submissions"
  const [experiments, setExperiments] = useState([]);
  const [submissions, setSubmissions] = useState([]);
  const [filterExpId, setFilterExpId] = useState("");
  const [comments, setComments] = useState({}); // { [submissionId]: string }
  const [expDates, setExpDates] = useState({}); // { [experimentId]: "YYYY-MM-DD" }
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Create experiment form state
  const [number, setNumber] = useState("");
  const [title, setTitle] = useState("");
  const [experimentDate, setExperimentDate] = useState("");
  const [aim, setAim] = useState("");
  const [description, setDescription] = useState("");
  const [algorithm, setAlgorithm] = useState("");
  const [creating, setCreating] = useState(false);

  async function loadAll(expFilter = filterExpId) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    try {
      const [expList, subList] = await Promise.all([
        fetchExperiments(token),
        fetchSubmissions(token, expFilter ? Number(expFilter) : null),
      ]);
      setExperiments(expList);
      setSubmissions(subList);
      const initialDates = {};
      for (const exp of expList) {
        initialDates[exp.id] = exp.experiment_date || "";
      }
      setExpDates(initialDates);
      const initialComments = {};
      for (const sub of subList) {
        initialComments[sub.id] = sub.faculty_comment || "";
      }
      setComments(initialComments);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadAll("");
  }, []);

  async function handleCreateExperiment(event) {
    event.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;

    setCreating(true);
    setError("");
    setNotice("");

    try {
      await createExperiment(token, {
        number: Number(number),
        title,
        aim,
        description,
        algorithm,
        experiment_date: experimentDate,
      });
      setNumber("");
      setTitle("");
      setExperimentDate("");
      setAim("");
      setDescription("");
      setAlgorithm("");
      setNotice("Experiment created.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  async function handleSaveDate(experimentId) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    const value = expDates[experimentId] || "";
    if (!value) {
      setError("Please select a valid experiment date.");
      return;
    }

    setError("");
    setNotice("");
    try {
      await updateExperimentDate(token, experimentId, value);
      setNotice("Experiment date saved.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleReview(submissionId, status) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;

    setError("");
    setNotice("");
    try {
      const comment = comments[submissionId] ?? "";
      await reviewSubmission(token, submissionId, status, comment);
      setNotice(
        status === "approved"
          ? "Submission approved."
          : "Changes requested with comment."
      );
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  function handleFilterChange(event) {
    const value = event.target.value;
    setFilterExpId(value);
    loadAll(value);
  }

  return (
    <div className="lab-page">
      <header className="lab-header">
        <div className="lab-brand">
          <span className="lab-title">College Lab Platform</span>
          <div className="nav-tabs">
            <button
              type="button"
              className={`tab-btn ${tab === "experiments" ? "active" : ""}`}
              onClick={() => {
                setTab("experiments");
                setNotice("");
              }}
            >
              Experiments ({experiments.length})
            </button>
            <button
              type="button"
              className={`tab-btn ${tab === "submissions" ? "active" : ""}`}
              onClick={() => {
                setTab("submissions");
                setNotice("");
                loadAll();
              }}
            >
              Submissions ({submissions.length})
            </button>
          </div>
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

      <main className="content-container">
        {error && <div className="error">{error}</div>}
        {notice && <div className="success-msg">{notice}</div>}

        {tab === "experiments" && (
          <div className="faculty-grid">
            <section className="panel-card">
              <h2 className="section-title">Create Experiment</h2>
              <form onSubmit={handleCreateExperiment} className="dark-form">
                <div className="field">
                  <label htmlFor="exp-number">Experiment Number</label>
                  <input
                    id="exp-number"
                    type="number"
                    min="1"
                    className="dark-input"
                    value={number}
                    onChange={(e) => setNumber(e.target.value)}
                    placeholder="e.g. 3"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="exp-title">Title</label>
                  <input
                    id="exp-title"
                    type="text"
                    className="dark-input"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Experiment title"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="exp-date">Experiment Date</label>
                  <input
                    id="exp-date"
                    type="date"
                    className="dark-input"
                    value={experimentDate}
                    onChange={(e) => setExperimentDate(e.target.value)}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="exp-aim">Aim</label>
                  <textarea
                    id="exp-aim"
                    rows={2}
                    className="dark-textarea"
                    value={aim}
                    onChange={(e) => setAim(e.target.value)}
                    placeholder="Objective of the experiment"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="exp-desc">Description</label>
                  <textarea
                    id="exp-desc"
                    rows={3}
                    className="dark-textarea"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Problem details and expected output"
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="exp-algo">Algorithm</label>
                  <textarea
                    id="exp-algo"
                    rows={4}
                    className="dark-textarea"
                    value={algorithm}
                    onChange={(e) => setAlgorithm(e.target.value)}
                    placeholder="Step-by-step algorithm"
                    required
                  />
                </div>
                <button type="submit" disabled={creating}>
                  {creating ? "Creating..." : "Create Experiment"}
                </button>
              </form>
            </section>

            <section>
              <h2 className="section-title">Experiments List</h2>
              <div className="item-list">
                {experiments.map((exp) => (
                  <div key={exp.id} className="item-card">
                    <div className="item-card-top">
                      <div>
                        <span className="exp-number">Exp {exp.number}</span>
                        <h3 className="item-title">{exp.title}</h3>
                        <p className="item-desc">{exp.aim}</p>
                      </div>
                      <span className="muted-sm">
                        {exp.submission_count ?? 0} submission
                        {exp.submission_count === 1 ? "" : "s"}
                      </span>
                    </div>
                    <div className="item-actions" style={{ marginTop: "0.75rem" }}>
                      <label htmlFor={`date-${exp.id}`} className="muted-sm">
                        Experiment date:
                      </label>
                      <input
                        id={`date-${exp.id}`}
                        type="date"
                        className="dark-input"
                        style={{ width: "auto" }}
                        value={expDates[exp.id] ?? ""}
                        onChange={(e) =>
                          setExpDates((prev) => ({
                            ...prev,
                            [exp.id]: e.target.value,
                          }))
                        }
                      />
                      <button
                        type="button"
                        className="primary-sm-btn"
                        onClick={() => handleSaveDate(exp.id)}
                      >
                        Save date
                      </button>
                      {!exp.experiment_date && (
                        <span className="status-badge status-changes_requested">
                          Date missing
                        </span>
                      )}
                    </div>
                  </div>
                ))}
                {experiments.length === 0 && (
                  <p className="muted-sm">No experiments yet.</p>
                )}
              </div>
            </section>
          </div>
        )}

        {tab === "submissions" && (
          <section>
            <div className="toolbar-row">
              <h2 className="section-title" style={{ marginBottom: 0 }}>
                Student Submissions
              </h2>
              <select
                className="dark-select"
                value={filterExpId}
                onChange={handleFilterChange}
              >
                <option value="">All experiments</option>
                {experiments.map((exp) => (
                  <option key={exp.id} value={exp.id}>
                    Exp {exp.number}: {exp.title}
                  </option>
                ))}
              </select>
            </div>

            {submissions.length === 0 && (
              <p className="muted-sm">No submissions yet.</p>
            )}

            <div className="item-list">
              {submissions.map((sub) => (
                <div key={sub.id} className="submission-card">
                  <div className="item-card-top">
                    <div>
                      <span className="exp-number">
                        Exp {sub.experiment_number}: {sub.experiment_title}
                      </span>
                      <h3 className="item-title">
                        {sub.student_name} ({sub.student_reg_no})
                      </h3>
                      <span className="muted-sm">
                        Submitted: {formatDate(sub.submitted_at)}
                      </span>
                    </div>
                    <span className={`status-badge status-${sub.status}`}>
                      {STATUS_LABELS[sub.status]}
                    </span>
                  </div>

                  <div className="sub-section">
                    <div className="sub-label">Code</div>
                    <pre className="sub-pre">{sub.code}</pre>
                  </div>

                  <div className="sub-section">
                    <div className="sub-label">
                      Server Output (Exit code: {sub.exit_code})
                    </div>
                    <div className="sub-output-box">
                      {sub.output && (
                        <pre className="output-stdout">{sub.output}</pre>
                      )}
                      {sub.stderr && (
                        <pre className="output-error">{sub.stderr}</pre>
                      )}
                      {!sub.output && !sub.stderr && (
                        <span className="output-status">(No output)</span>
                      )}
                    </div>
                  </div>

                  <div className="sub-section">
                    <div className="sub-label">Student Result</div>
                    <p className="sub-result-text">{sub.result}</p>
                  </div>

                  <div className="review-box">
                    <label htmlFor={`comment-${sub.id}`} className="sub-label">
                      Comment
                    </label>
                    <textarea
                      id={`comment-${sub.id}`}
                      rows={2}
                      className="dark-textarea"
                      value={comments[sub.id] ?? ""}
                      onChange={(e) =>
                        setComments((prev) => ({
                          ...prev,
                          [sub.id]: e.target.value,
                        }))
                      }
                      placeholder="Write feedback for the student..."
                    />
                    <div className="review-actions">
                      <button
                        type="button"
                        className="run-btn"
                        onClick={() => handleReview(sub.id, "approved")}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="warn-btn"
                        onClick={() => handleReview(sub.id, "changes_requested")}
                      >
                        Request changes
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
