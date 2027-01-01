import { useCallback, useEffect, useState } from "react";
import DashboardLayout from "./components/DashboardLayout.jsx";
import { HeroBanner } from "./PortalShell.jsx";
import useAutoRefresh from "./useAutoRefresh.js";
import {
  TOKEN_KEY,
  changePassword,
  createExperiment,
  createExperimentFromFile,
  createFacultyReschedule,
  downloadStudentRecord,
  fetchExperiments,
  fetchFacultyReschedules,
  fetchFacultySections,
  fetchFacultyStudents,
  fetchMarkLogs,
  fetchSubmissions,
  reopenSubmission,
  reviewSubmission,
  setExperimentUnlock,
  updateExperimentDate,
} from "./api.js";

const STATUS_LABELS = {
  submitted: "Submitted",
  approved: "Approved",
  changes_requested: "Changes Requested",
};

const NAV_ITEMS = [
  { key: "home", label: "Home" },
  { key: "approvals", label: "Approvals" },
  { key: "students", label: "Students" },
  { key: "account", label: "Account" },
];

function formatDate(isoString) {
  if (!isoString) return "";
  const normalized = isoString.endsWith("Z") ? isoString : `${isoString}Z`;
  return new Date(normalized).toLocaleString();
}

export default function FacultyPage({ user, onLogout }) {
  const [activeNav, setActiveNav] = useState("home");
  const [sections, setSections] = useState([]);
  const [experiments, setExperiments] = useState([]);
  const [submissions, setSubmissions] = useState([]);
  const [students, setStudents] = useState([]);
  const [reschedules, setReschedules] = useState([]);
  const [filterExpId, setFilterExpId] = useState("");
  const [comments, setComments] = useState({});
  const [marksMap, setMarksMap] = useState({});
  const [markLogsBySub, setMarkLogsBySub] = useState({});
  const [expDates, setExpDates] = useState({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Create experiment form state (manual or from file)
  const [number, setNumber] = useState("");
  const [title, setTitle] = useState("");
  const [experimentDate, setExperimentDate] = useState("");
  const [aim, setAim] = useState("");
  const [description, setDescription] = useState("");
  const [algorithm, setAlgorithm] = useState("");
  const [expFile, setExpFile] = useState(null);
  const [selectedLabBatch, setSelectedLabBatch] = useState("");
  const [creating, setCreating] = useState(false);

  // Reschedule / makeup form state
  const [reschedSection, setReschedSection] = useState("");
  const [reschedDate, setReschedDate] = useState("");
  const [reschedStart, setReschedStart] = useState("09:00");
  const [reschedEnd, setReschedEnd] = useState("12:00");
  const [reschedType, setReschedType] = useState("makeup");
  const [reschedNote, setReschedNote] = useState("");

  // Account password change state
  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [pwMsg, setPwMsg] = useState("");
  const [pwError, setPwError] = useState("");
  const [changingPw, setChangingPw] = useState(false);

  const loadAll = useCallback(async (expFilter = filterExpId, { silent = false } = {}) => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    if (!silent) setError("");
    try {
      const [secList, expList, subList, stuList, resList] = await Promise.all([
        fetchFacultySections(token).catch(() => []),
        fetchExperiments(token),
        fetchSubmissions(token, expFilter ? Number(expFilter) : null),
        fetchFacultyStudents(token).catch(() => []),
        fetchFacultyReschedules(token).catch(() => []),
      ]);
      setSections(secList);
      setExperiments(expList);
      setSubmissions(subList);
      setStudents(stuList);
      setReschedules(resList);

      if (secList.length > 0 && !reschedSection) {
        setReschedSection(`${secList[0].lab_id}:${secList[0].batch_id}`);
      }
      if (secList.length === 1 && !selectedLabBatch) {
        setSelectedLabBatch(`${secList[0].lab_id}:${secList[0].batch_id}`);
      }

      setExpDates((prev) => {
        const next = silent ? { ...prev } : {};
        for (const exp of expList) {
          if (!silent || next[exp.id] === undefined) {
            next[exp.id] = exp.experiment_date || "";
          }
        }
        return next;
      });

      setComments((prev) => {
        const next = silent ? { ...prev } : {};
        for (const sub of subList) {
          if (!silent || next[sub.id] === undefined) {
            next[sub.id] = sub.faculty_comment || "";
          }
        }
        return next;
      });

      setMarksMap((prev) => {
        const next = silent ? { ...prev } : {};
        for (const sub of subList) {
          if (!silent || next[sub.id] === undefined) {
            next[sub.id] = sub.marks ?? "";
          }
        }
        return next;
      });
    } catch (err) {
      if (!silent) setError(err.message);
    }
  }, [filterExpId, reschedSection, selectedLabBatch]);

  useEffect(() => {
    loadAll("");
  }, []);

  useAutoRefresh(() => loadAll(filterExpId, { silent: true }), 5000, true);

  async function handleCreateExperiment(event) {
    event.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;

    setCreating(true);
    setError("");
    setNotice("");

    let labId = null;
    let batchId = null;
    if (selectedLabBatch) {
      const [l, b] = selectedLabBatch.split(":");
      labId = Number(l);
      batchId = b ? Number(b) : null;
    }

    try {
      if (expFile) {
        const fd = new FormData();
        fd.append("number", String(Number(number)));
        fd.append("title", title);
        fd.append("aim", aim);
        fd.append("description", description);
        fd.append("algorithm", algorithm);
        if (experimentDate) fd.append("experiment_date", experimentDate);
        if (labId) fd.append("lab_id", String(labId));
        if (batchId) fd.append("batch_id", String(batchId));
        fd.append("file", expFile);
        await createExperimentFromFile(token, fd);
      } else {
        const payload = {
          number: Number(number),
          title,
          aim,
          description,
          algorithm,
          experiment_date: experimentDate,
        };
        if (labId) payload.lab_id = labId;
        if (batchId) payload.batch_id = batchId;
        await createExperiment(token, payload);
      }
      setNumber("");
      setTitle("");
      setExperimentDate("");
      setAim("");
      setDescription("");
      setAlgorithm("");
      setExpFile(null);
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

  async function handleToggleUnlock(experimentId, batchId, isUnlocked) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await setExperimentUnlock(token, experimentId, batchId, isUnlocked);
      setNotice(isUnlocked ? "Experiment unlocked for section." : "Experiment locked for section.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateReschedule(event) {
    event.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token || !reschedSection) return;
    const [labId, batchId] = reschedSection.split(":").map(Number);
    setError("");
    setNotice("");
    try {
      await createFacultyReschedule(token, {
        lab_id: labId,
        batch_id: batchId,
        override_date: reschedDate,
        start_time: reschedStart,
        end_time: reschedEnd,
        override_type: reschedType,
        note: reschedNote,
      });
      setReschedNote("");
      setNotice("Session schedule override saved.");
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
      const marks = marksMap[submissionId];
      await reviewSubmission(token, submissionId, status, comment, marks);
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

  async function handleReopen(submissionId) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await reopenSubmission(token, submissionId, comments[submissionId] ?? "");
      setNotice("Submission reopened for student revision.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleToggleMarkLogs(submissionId) {
    if (markLogsBySub[submissionId]) {
      setMarkLogsBySub((prev) => {
        const next = { ...prev };
        delete next[submissionId];
        return next;
      });
      return;
    }
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    try {
      const logs = await fetchMarkLogs(token, submissionId);
      setMarkLogsBySub((prev) => ({ ...prev, [submissionId]: logs }));
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDownloadStudentRecord(stu) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    try {
      await downloadStudentRecord(token, stu.id, stu.reg_no);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleAccountPasswordChange(event) {
    event.preventDefault();
    setPwMsg("");
    setPwError("");
    if (newPw.length < 10) {
      setPwError("New password must be at least 10 characters.");
      return;
    }
    if (newPw !== confirmPw) {
      setPwError("Confirmation does not match new password.");
      return;
    }
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setChangingPw(true);
    try {
      await changePassword(token, currentPw, newPw);
      setPwMsg("Password updated. Please sign in again with your new password.");
      setCurrentPw("");
      setNewPw("");
      setConfirmPw("");
    } catch (err) {
      setPwError(err.message);
    } finally {
      setChangingPw(false);
    }
  }

  function handleFilterChange(event) {
    const value = event.target.value;
    setFilterExpId(value);
    loadAll(value);
  }

  const pendingCount = submissions.filter((s) => s.status === "submitted").length;
  const approvedCount = submissions.filter((s) => s.status === "approved").length;
  const initials = (user.name || user.reg_no || "F")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");

  return (
    <DashboardLayout
      pageTitle="Faculty Portal"
      user={user}
      role="faculty"
      navItems={NAV_ITEMS}
      activeNav={activeNav}
      onSelectNav={(key) => { setActiveNav(key); setNotice(""); setError(""); }}
      onLogout={onLogout}
    >
          {error && <div className="error">{error}</div>}
          {notice && <div className="success-msg">{notice}</div>}

          {activeNav === "home" && (
            <>
              <HeroBanner
                badge="Faculty Portal"
                title={`Welcome, ${user.name}`}
                subtitle={`${sections.length} assigned section(s) · ${experiments.length} experiment(s)`}
                asideLabel="Pending Approvals"
                asideTitle={String(pendingCount)}
                asideSub="Submissions awaiting review"
              />
              {sections.length > 0 && (
                <div className="session-banner">
                  Assigned sections:{" "}
                  <strong>
                    {sections
                      .map((s) => `${s.lab_code} (${s.batch_name})${s.is_substitute ? " [Substitute]" : ""}`)
                      .join(", ")}
                  </strong>
                </div>
              )}

              <div className="home-grid" style={{ marginBottom: "1.25rem" }}>
                <div className="stat-card">
                  <div className="stat-value">{sections.length}</div>
                  <div className="stat-label">Assigned Sections</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{experiments.length}</div>
                  <div className="stat-label">Experiments</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{pendingCount}</div>
                  <div className="stat-label">Pending Approvals</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{students.length}</div>
                  <div className="stat-label">Students</div>
                </div>
              </div>

              <div className="faculty-grid">
                <section className="panel-card">
                  <h2 className="section-title">Create Experiment</h2>
                  <form onSubmit={handleCreateExperiment} className="dark-form">
                    {sections.length > 1 && (
                      <div className="field">
                        <label htmlFor="exp-scope">Lab / Section</label>
                        <select
                          id="exp-scope"
                          className="dark-select"
                          value={selectedLabBatch}
                          onChange={(e) => setSelectedLabBatch(e.target.value)}
                          required
                        >
                          <option value="">Select section...</option>
                          {sections.map((s) => (
                            <option key={`${s.lab_id}:${s.batch_id}`} value={`${s.lab_id}:${s.batch_id}`}>
                              {s.lab_name} — {s.batch_name}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}
                    <div className="field">
                      <label htmlFor="exp-file">Reference File (optional, .txt/.md/.py)</label>
                      <input
                        id="exp-file"
                        type="file"
                        accept=".txt,.md,.py"
                        className="dark-input"
                        onChange={(e) => setExpFile(e.target.files?.[0] || null)}
                      />
                    </div>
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
                            Date:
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
                        {sections.filter((s) => s.lab_id === exp.lab_id).length > 0 && (
                          <div className="item-actions" style={{ marginTop: "0.55rem" }}>
                            {sections
                              .filter((s) => s.lab_id === exp.lab_id)
                              .map((s) => {
                                const isUnlocked = exp.unlock_states?.[s.batch_id] ?? true;
                                return (
                                  <span key={s.batch_id} style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center" }}>
                                    <span className="muted-sm">{s.batch_name}:</span>
                                    <span className={`status-badge ${isUnlocked ? "status-approved" : "status-changes_requested"}`}>
                                      {isUnlocked ? "Unlocked" : "Locked"}
                                    </span>
                                    <button
                                      type="button"
                                      className={isUnlocked ? "primary-sm-btn" : "secondary-sm-btn"}
                                      disabled={isUnlocked}
                                      onClick={() => handleToggleUnlock(exp.id, s.batch_id, true)}
                                    >
                                      Unlock
                                    </button>
                                    <button
                                      type="button"
                                      className={!isUnlocked ? "primary-sm-btn" : "secondary-sm-btn"}
                                      disabled={!isUnlocked}
                                      onClick={() => handleToggleUnlock(exp.id, s.batch_id, false)}
                                    >
                                      Lock
                                    </button>
                                  </span>
                                );
                              })}
                          </div>
                        )}
                      </div>
                    ))}
                    {experiments.length === 0 && (
                      <p className="muted-sm">No experiments yet.</p>
                    )}
                  </div>

                  {sections.length > 0 && (
                    <div className="panel-card" style={{ marginTop: "1rem" }}>
                      <h3 className="section-title" style={{ fontSize: "1rem" }}>
                        Reschedule / Makeup Session
                      </h3>
                      <form onSubmit={handleCreateReschedule} className="dark-form">
                        <div className="field">
                          <label htmlFor="resched-sec">Section</label>
                          <select
                            id="resched-sec"
                            className="dark-select"
                            value={reschedSection}
                            onChange={(e) => setReschedSection(e.target.value)}
                          >
                            {sections.map((s) => (
                              <option key={`${s.lab_id}:${s.batch_id}`} value={`${s.lab_id}:${s.batch_id}`}>
                                {s.lab_code} — {s.batch_name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="field">
                          <label htmlFor="resched-date">Date</label>
                          <input
                            id="resched-date"
                            type="date"
                            className="dark-input"
                            value={reschedDate}
                            onChange={(e) => setReschedDate(e.target.value)}
                            required
                          />
                        </div>
                        <div style={{ display: "flex", gap: "0.5rem" }}>
                          <div className="field" style={{ flex: 1 }}>
                            <label htmlFor="resched-start">Start</label>
                            <input
                              id="resched-start"
                              type="time"
                              className="dark-input"
                              value={reschedStart}
                              onChange={(e) => setReschedStart(e.target.value)}
                              required
                            />
                          </div>
                          <div className="field" style={{ flex: 1 }}>
                            <label htmlFor="resched-end">End</label>
                            <input
                              id="resched-end"
                              type="time"
                              className="dark-input"
                              value={reschedEnd}
                              onChange={(e) => setReschedEnd(e.target.value)}
                              required
                            />
                          </div>
                        </div>
                        <div className="field">
                          <label htmlFor="resched-type">Type</label>
                          <select
                            id="resched-type"
                            className="dark-select"
                            value={reschedType}
                            onChange={(e) => setReschedType(e.target.value)}
                          >
                            <option value="makeup">Makeup</option>
                            <option value="rescheduled">Rescheduled</option>
                            <option value="cancelled">Cancelled</option>
                          </select>
                        </div>
                        <div className="field">
                          <label htmlFor="resched-note">Reason / Note</label>
                          <input
                            id="resched-note"
                            type="text"
                            className="dark-input"
                            value={reschedNote}
                            onChange={(e) => setReschedNote(e.target.value)}
                            placeholder="e.g. Holiday makeup lab"
                          />
                        </div>
                        <button type="submit">Save Schedule Override</button>
                      </form>
                      {reschedules.length > 0 && (
                        <div style={{ marginTop: "0.75rem" }}>
                          {reschedules.slice(0, 5).map((r) => (
                            <div key={r.id} className="muted-sm" style={{ marginTop: "0.25rem" }}>
                              {r.override_date} ({r.start_time}–{r.end_time}) · {r.override_type}
                              {r.note ? ` — ${r.note}` : ""}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </section>
              </div>
            </>
          )}

          {activeNav === "approvals" && (
            <section>
              <div className="toolbar-row">
                <h2 className="section-title" style={{ marginBottom: 0 }}>
                  Approvals ({submissions.length}) · Approved: {approvedCount}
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
                          {sub.marks !== null && sub.marks !== undefined
                            ? ` · Marks: ${sub.marks}/100`
                            : ""}
                        </span>
                      </div>
                      <span className={`status-badge status-${sub.status}`}>
                        {STATUS_LABELS[sub.status]}
                      </span>
                    </div>

                    {sub.similar_matches && sub.similar_matches.length > 0 && (
                      <div className="similarity-warning" role="alert">
                        <strong>Similar-code warning:</strong>{" "}
                        {sub.similar_matches
                          .map((m) => `${m.student_reg_no} (${m.similarity_percent}%)`)
                          .join(", ")}
                      </div>
                    )}

                    <div className="sub-section">
                      <div className="sub-label">Code</div>
                      <pre className="sub-pre">{sub.code}</pre>
                    </div>

                    <div className="sub-section">
                      <div className="sub-label">
                        Server Output (Exit code: {sub.exit_code})
                      </div>
                      <div className="sub-output-box">
                        {sub.output && <pre className="output-stdout">{sub.output}</pre>}
                        {sub.stderr && <pre className="output-error">{sub.stderr}</pre>}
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
                      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "flex-end" }}>
                        <div style={{ flex: 2, minWidth: 220 }}>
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
                            placeholder="Write feedback for the student (optional for approval)"
                          />
                        </div>
                        <div style={{ width: 110 }}>
                          <label htmlFor={`marks-${sub.id}`} className="sub-label">
                            Marks (0–100)
                          </label>
                          <input
                            id={`marks-${sub.id}`}
                            type="number"
                            min="0"
                            max="100"
                            className="dark-input"
                            value={marksMap[sub.id] ?? ""}
                            onChange={(e) =>
                              setMarksMap((prev) => ({
                                ...prev,
                                [sub.id]: e.target.value,
                              }))
                            }
                            placeholder="e.g. 95"
                          />
                        </div>
                      </div>
                      <div className="review-actions">
                        <button
                          type="button"
                          className="approve-btn"
                          onClick={() => handleReview(sub.id, "approved")}
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          className="changes-btn"
                          onClick={() => handleReview(sub.id, "changes_requested")}
                        >
                          Request Changes
                        </button>
                        {sub.status === "approved" && (
                          <button
                            type="button"
                            className="secondary-sm-btn"
                            onClick={() => handleReopen(sub.id)}
                          >
                            Reopen
                          </button>
                        )}
                        <button
                          type="button"
                          className="secondary-sm-btn"
                          onClick={() => handleToggleMarkLogs(sub.id)}
                        >
                          {markLogsBySub[sub.id] ? "Hide Mark Log" : "Mark Log"}
                        </button>
                      </div>

                      {markLogsBySub[sub.id] && (
                        <div style={{ marginTop: "0.65rem" }}>
                          {markLogsBySub[sub.id].length === 0 ? (
                            <span className="muted-sm">No mark changes logged yet.</span>
                          ) : (
                            markLogsBySub[sub.id].map((log) => (
                              <div key={log.id} className="muted-sm">
                                {formatDate(log.created_at)} · {log.changed_by_name}:{" "}
                                {log.old_marks ?? "—"} → {log.new_marks ?? "—"} ({log.reason})
                              </div>
                            ))
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {activeNav === "students" && (
            <section>
              <h2 className="section-title">Students ({students.length})</h2>
              {students.length === 0 ? (
                <p className="muted-sm">No students in your assigned sections yet.</p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Reg. No</th>
                        <th>Student</th>
                        <th>Section</th>
                        <th>Email</th>
                        <th>Submitted</th>
                        <th>Approved</th>
                        <th>Record</th>
                      </tr>
                    </thead>
                    <tbody>
                      {students.map((stu) => (
                        <tr key={stu.id}>
                          <td className="mono">{stu.reg_no}</td>
                          <td>{stu.name}</td>
                          <td>{stu.batch_names.join(", ")}</td>
                          <td>{stu.email || "—"}</td>
                          <td>{stu.submitted_count}</td>
                          <td>{stu.approved_count}/{stu.total_experiments}</td>
                          <td>
                            <button
                              type="button"
                              className="primary-sm-btn"
                              onClick={() => handleDownloadStudentRecord(stu)}
                            >
                              Download Record
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {activeNav === "account" && (
            <>
              <h2 className="section-title">Account</h2>
              <div className="item-card" style={{ maxWidth: 480 }}>
                <div className="info-row">
                  <span className="info-label">Name</span>
                  <span className="info-value">{user.name}</span>
                </div>
                <div className="info-row">
                  <span className="info-label">Faculty ID</span>
                  <span className="info-value">{user.reg_no}</span>
                </div>
                {user.email && (
                  <div className="info-row">
                    <span className="info-label">Email</span>
                    <span className="info-value">{user.email}</span>
                  </div>
                )}
                <div className="info-row" style={{ borderBottom: "none" }}>
                  <span className="info-label">Role</span>
                  <span className="role-badge">{user.role}</span>
                </div>
              </div>

              <div className="item-card" style={{ maxWidth: 480, marginTop: "1rem" }}>
                <h3 className="item-title" style={{ marginBottom: "0.75rem" }}>
                  Change Password
                </h3>
                {pwMsg && <div className="auth-success">{pwMsg}</div>}
                {pwError && <div className="error">{pwError}</div>}
                <form onSubmit={handleAccountPasswordChange} className="dark-form">
                  <div className="field">
                    <label htmlFor="fac-cur-pw">Current Password</label>
                    <input
                      id="fac-cur-pw"
                      type="password"
                      value={currentPw}
                      onChange={(e) => setCurrentPw(e.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="fac-new-pw">New Password</label>
                    <input
                      id="fac-new-pw"
                      type="password"
                      value={newPw}
                      onChange={(e) => setNewPw(e.target.value)}
                      placeholder="At least 10 characters"
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="fac-conf-pw">Confirm New Password</label>
                    <input
                      id="fac-conf-pw"
                      type="password"
                      value={confirmPw}
                      onChange={(e) => setConfirmPw(e.target.value)}
                      required
                    />
                  </div>
                  <button type="submit" disabled={changingPw}>
                    {changingPw ? "Updating..." : "Update Password"}
                  </button>
                </form>
              </div>
            </>
          )}
    </DashboardLayout>
  );
}
