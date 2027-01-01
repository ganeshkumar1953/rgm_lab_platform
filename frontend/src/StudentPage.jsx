import { useCallback, useEffect, useState } from "react";
import DashboardLayout from "./components/DashboardLayout.jsx";
import ProfilePasswordView from "./components/ProfilePasswordView.jsx";
import {
  TOKEN_KEY,
  downloadRecord,
  fetchExperiment,
  fetchExperiments,
  fetchStudentSessionStatus,
} from "./api.js";
import LabPage from "./LabPage.jsx";
import useAutoRefresh from "./useAutoRefresh.js";

const STATUS_LABELS = {
  not_started: "Not Started",
  submitted: "Submitted",
  approved: "Approved",
  changes_requested: "Changes Requested",
};

const NAV_ITEMS = [
  { key: "home", label: "Dashboard" },
  { key: "labs", label: "My Labs" },
  { key: "submissions", label: "Submissions" },
  { key: "record", label: "Lab Record" },
  { key: "archive", label: "Past Semesters" },
  { key: "account", label: "Profile & Password" },
];

// Typed fallback semesters for Past Semesters Archive (Read-Only) until backend archive API exists
const ARCHIVED_SEMESTERS = [
  {
    id: "sem3",
    label: "Semester III (2025–26)",
    labs: [],
  },
  {
    id: "sem2",
    label: "Semester II (2025)",
    labs: [],
  },
  {
    id: "sem1",
    label: "Semester I (2024–25)",
    labs: [],
  },
];

function getLabCode(labName) {
  const upper = (labName || "LAB").toUpperCase();
  if (upper.includes("MACHINE LEARNING") || upper.includes("ML")) return "ML";
  if (upper.includes("CRYPTOGRAPHY") || upper.includes("CNS")) return "CNS";
  return upper
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0])
    .join("");
}

export default function StudentPage({ user, onLogout }) {
  const [activeNav, setActiveNav] = useState("home");
  const [selectedLabFilter, setSelectedLabFilter] = useState("ALL");
  const [submissionFilter, setSubmissionFilter] = useState("ALL");
  const [archiveSemId, setArchiveSemId] = useState("sem3");
  const [experiments, setExperiments] = useState([]);
  const [sessionStatus, setSessionStatus] = useState(null);
  const [selectedExperiment, setSelectedExperiment] = useState(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");

  const loadData = useCallback(async ({ silent = false } = {}) => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    if (!silent) {
      setLoading(true);
      setError("");
    }
    try {
      const [list, sess] = await Promise.all([
        fetchExperiments(token),
        fetchStudentSessionStatus(token).catch(() => null),
      ]);
      setExperiments(list);
      if (sess) setSessionStatus(sess);
    } catch (err) {
      if (!silent) setError(err.message);
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useAutoRefresh(() => loadData({ silent: true }), 5000, !selectedExperiment);

  // Student-only auto-logout when the active timetabled lab period ends
  useEffect(() => {
    if (!sessionStatus?.timetable_configured || !sessionStatus?.period_end_at) {
      return;
    }
    const endMs = new Date(sessionStatus.period_end_at).getTime();
    const delayMs = endMs - Date.now();
    if (Number.isNaN(endMs)) return;
    if (delayMs <= 0) {
      onLogout();
      return;
    }
    const timer = setTimeout(() => {
      onLogout();
    }, delayMs);
    return () => clearTimeout(timer);
  }, [sessionStatus, onLogout]);

  async function handleOpen(experimentId) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    try {
      const detail = await fetchExperiment(token, experimentId);
      setSelectedExperiment(detail);
    } catch (err) {
      setError(err.message);
    }
  }

  function handleBack() {
    setSelectedExperiment(null);
    loadData();
  }

  async function handleDownloadRecord(labId = null) {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setDownloading(true);
    setError("");
    try {
      await downloadRecord(token, user.reg_no, labId);
    } catch (err) {
      setError(err.message);
    } finally {
      setDownloading(false);
    }
  }

  if (selectedExperiment) {
    return (
      <LabPage
        user={user}
        experiment={selectedExperiment}
        onBack={handleBack}
        onLogout={onLogout}
      />
    );
  }

  const approvedExps = experiments.filter((exp) => exp.my_status === "approved");
  const submittedOnlyExps = experiments.filter((exp) => exp.my_status === "submitted");
  const changesExps = experiments.filter((exp) => exp.my_status === "changes_requested");
  const submittedExps = experiments.filter(
    (exp) => exp.my_status && exp.my_status !== "not_started"
  );
  const missingDateExps = approvedExps.filter((exp) => !exp.experiment_date);

  let downloadBlockReason = "";
  if (!loading && experiments.length === 0) {
    downloadBlockReason = "No experiments available.";
  } else if (!loading && approvedExps.length === 0) {
    downloadBlockReason = "At least one approved experiment is required.";
  } else if (!loading && approvedExps.length < experiments.length) {
    downloadBlockReason = `All ${experiments.length} lab experiments must be approved (${approvedExps.length}/${experiments.length}).`;
  } else if (!loading && missingDateExps.length > 0) {
    downloadBlockReason =
      "Missing experiment date for Exp " +
      missingDateExps.map((exp) => exp.number).join(", ") +
      ".";
  }

  // Group experiments by lab_name
  const groupedLabs = new Map();
  for (const exp of experiments) {
    const labName = exp.lab_name || "General Lab";
    if (!groupedLabs.has(labName)) {
      groupedLabs.set(labName, []);
    }
    groupedLabs.get(labName).push(exp);
  }
  const labEntries = Array.from(groupedLabs.entries()).map(([labName, list]) => {
    const sorted = [...list].sort((a, b) => a.number - b.number);
    const approved = sorted.filter((e) => e.my_status === "approved").length;
    const pct = sorted.length ? Math.round((approved / sorted.length) * 100) : 0;
    return {
      labName,
      code: getLabCode(labName),
      labId: sorted[0]?.lab_id || null,
      experiments: sorted,
      approved,
      total: sorted.length,
      pct,
    };
  });

  const visibleLabEntries =
    selectedLabFilter === "ALL"
      ? labEntries
      : labEntries.filter((l) => l.labName === selectedLabFilter);

  const upcomingExps = [...experiments]
    .filter((e) => e.my_status !== "approved")
    .sort((a, b) => a.number - b.number)
    .slice(0, 5);

  const feedbackExps = experiments.filter((e) => e.my_faculty_comment).slice(0, 4);

  const filteredSubmissions =
    submissionFilter === "ALL"
      ? submittedExps
      : submittedExps.filter((e) => e.my_status === submissionFilter);

  const activeArchiveSem =
    ARCHIVED_SEMESTERS.find((s) => s.id === archiveSemId) || ARCHIVED_SEMESTERS[0];

  return (
    <DashboardLayout
      pageTitle="Student Portal"
      user={user}
      role="student"
      navItems={NAV_ITEMS}
      activeNav={activeNav}
      onSelectNav={setActiveNav}
      onLogout={onLogout}
      headerRight={
        <span className="st-pill st-pill-gold">
          <span className="material-symbols-outlined">badge</span>
          {user.reg_no}
        </span>
      }
    >
      <div className="st-page-stack">
        {error && (
          <div className="st-alert st-alert-error" role="alert">
            {error}
          </div>
        )}

        {sessionStatus && sessionStatus.timetable_configured && (
          <div
            className={`st-alert ${
              sessionStatus.is_open_now ? "st-alert-success" : "st-alert-info"
            }`}
            style={{ marginBottom: 0 }}
          >
            {sessionStatus.is_open_now ? (
              <>
                <strong>Active Lab Session:</strong>{" "}
                {sessionStatus.open_labs.map((l) => `${l.lab_name} (${l.end_time})`).join(", ")}
                {" · "}You will be signed out automatically when the period ends.
              </>
            ) : (
              <>
                <strong>Lab Closed:</strong> {sessionStatus.reason || "Outside timetabled lab hours."}
              </>
            )}
          </div>
        )}

        {activeNav === "home" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Welcome, {user.name}</h2>
                <p className="st-page-sub">
                  Department of Computer Science &amp; Engineering · Roll No: {user.reg_no}
                </p>
              </div>
              <div className="st-chip-row">
                <button
                  type="button"
                  className="st-btn st-btn-secondary"
                  onClick={() => setActiveNav("archive")}
                >
                  <span className="material-symbols-outlined">history</span>
                  Past Semesters
                </button>
                <button
                  type="button"
                  className="st-btn st-btn-primary"
                  onClick={() => setActiveNav("record")}
                >
                  <span className="material-symbols-outlined">picture_as_pdf</span>
                  Lab Record
                </button>
              </div>
            </div>

            <div className="st-kpi-grid">
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Total Experiments</div>
                  <div className="st-kpi-value">{experiments.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">science</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Approved</div>
                  <div className="st-kpi-value">{approvedExps.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">verified</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Submitted</div>
                  <div className="st-kpi-value">{submittedOnlyExps.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">upload_file</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Needs Resubmission</div>
                  <div className="st-kpi-value">{changesExps.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">rate_review</span>
                </span>
              </div>
            </div>

            <div className="st-dash-split">
              <section className="st-card">
                <div className="st-card-head">
                  <div>
                    <h3 className="st-card-title">Active Semester Labs</h3>
                    <p className="st-card-sub">
                      {labEntries.length} assigned lab(s) · Click Open Lab to view experiments
                    </p>
                  </div>
                </div>

                {loading ? (
                  <p className="muted-sm">Loading labs...</p>
                ) : labEntries.length === 0 ? (
                  <p className="muted-sm">
                    No active labs or unlocked experiments right now.
                  </p>
                ) : (
                  <div className="st-labs-grid">
                    {labEntries.map((lab) => (
                      <div key={lab.labName} className="st-lab-card">
                        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                          <span className="st-lab-badge">{lab.code}</span>
                          <div style={{ minWidth: 0 }}>
                            <div
                              style={{
                                fontWeight: 700,
                                color: "var(--primary)",
                                fontSize: "0.96rem",
                              }}
                            >
                              {lab.labName}
                            </div>
                            <div className="muted-sm">
                              {lab.total} experiment(s)
                            </div>
                          </div>
                        </div>

                        <div>
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              fontSize: "0.8rem",
                              marginBottom: 6,
                              color: "var(--on-surface-variant)",
                            }}
                          >
                            <span>Progress</span>
                            <strong>
                              {lab.approved} / {lab.total} ({lab.pct}%)
                            </strong>
                          </div>
                          <div className="st-progress-track">
                            <div
                              className="st-progress-fill"
                              style={{ width: `${lab.pct}%` }}
                            />
                          </div>
                        </div>

                        <button
                          type="button"
                          className="st-btn st-btn-primary"
                          onClick={() => {
                            setSelectedLabFilter(lab.labName);
                            setActiveNav("labs");
                          }}
                        >
                          <span>Open Lab</span>
                          <span className="material-symbols-outlined">arrow_forward</span>
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <div className="st-page-stack" style={{ gap: 14 }}>
                <section className="st-card">
                  <div className="st-card-head">
                    <h3 className="st-card-title">Upcoming &amp; Pending</h3>
                  </div>
                  {upcomingExps.length === 0 ? (
                    <p className="muted-sm">All visible experiments are approved.</p>
                  ) : (
                    <div className="st-kv-list">
                      {upcomingExps.map((exp) => {
                        const statusKey = exp.my_status || "not_started";
                        return (
                          <div
                            key={exp.id}
                            className="st-kv-row"
                            style={{ alignItems: "center" }}
                          >
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontWeight: 600, color: "var(--primary)" }}>
                                Exp {exp.number}: {exp.title}
                              </div>
                              <div className="muted-sm">
                                {exp.experiment_date || "Date not set"} ·{" "}
                                {STATUS_LABELS[statusKey]}
                              </div>
                            </div>
                            <button
                              type="button"
                              className="st-btn st-btn-secondary"
                              onClick={() => handleOpen(exp.id)}
                            >
                              Open
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>

                <section className="st-card">
                  <div className="st-card-head">
                    <h3 className="st-card-title">Recent Faculty Feedback</h3>
                  </div>
                  {feedbackExps.length === 0 ? (
                    <p className="muted-sm">No faculty remarks yet.</p>
                  ) : (
                    <div className="st-kv-list">
                      {feedbackExps.map((exp) => (
                        <div key={exp.id} className="st-kv-row" style={{ display: "block" }}>
                          <div style={{ fontWeight: 600, color: "var(--primary)" }}>
                            Exp {exp.number}: {exp.title}
                          </div>
                          <div className="muted-sm" style={{ marginTop: 4 }}>
                            {exp.my_faculty_comment}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              </div>
            </div>
          </>
        )}

        {activeNav === "labs" && (
          <>
            <div className="st-page-header">
              <div>
                <div className="muted-sm" style={{ marginBottom: 4 }}>
                  <button
                    type="button"
                    className="st-link-btn"
                    onClick={() => setActiveNav("home")}
                  >
                    Dashboard
                  </button>{" "}
                  / {selectedLabFilter === "ALL" ? "All Labs" : selectedLabFilter}
                </div>
                <h2 className="st-page-title">
                  {selectedLabFilter === "ALL"
                    ? "Lab Detail & Experiment List"
                    : selectedLabFilter}
                </h2>
                <p className="st-page-sub">
                  {approvedExps.length} / {experiments.length} Approved · Open an experiment to code, run, and submit.
                </p>
              </div>
              <div className="st-chip-row">
                <button
                  type="button"
                  className="st-btn st-btn-secondary"
                  onClick={() => setActiveNav("record")}
                >
                  <span className="material-symbols-outlined">visibility</span>
                  Preview Record
                </button>
                <button
                  type="button"
                  className="st-btn st-btn-primary"
                  onClick={() => handleDownloadRecord()}
                  disabled={downloading || Boolean(downloadBlockReason)}
                  title={downloadBlockReason || "Download verified lab record PDF"}
                >
                  <span className="material-symbols-outlined">picture_as_pdf</span>
                  {downloading ? "Generating PDF..." : "Download Lab Record PDF"}
                </button>
              </div>
            </div>

            {downloadBlockReason && (
              <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                <strong>Record Download Locked:</strong> {downloadBlockReason}
              </div>
            )}

            {labEntries.length > 1 && (
              <div className="st-chip-row">
                <button
                  type="button"
                  className={`st-chip ${selectedLabFilter === "ALL" ? "st-chip-active" : ""}`}
                  onClick={() => setSelectedLabFilter("ALL")}
                >
                  All Labs ({experiments.length})
                </button>
                {labEntries.map((lab) => (
                  <button
                    key={lab.labName}
                    type="button"
                    className={`st-chip ${
                      selectedLabFilter === lab.labName ? "st-chip-active" : ""
                    }`}
                    onClick={() => setSelectedLabFilter(lab.labName)}
                  >
                    {lab.labName} ({lab.total})
                  </button>
                ))}
              </div>
            )}

            {loading ? (
              <p className="muted-sm">Loading experiments...</p>
            ) : visibleLabEntries.length === 0 ? (
              <div className="st-card">
                <p className="muted-sm" style={{ margin: 0 }}>
                  No unlocked experiments available right now. Check during your scheduled lab period.
                </p>
              </div>
            ) : (
              visibleLabEntries.map((lab) => (
                <section key={lab.labName} className="st-card">
                  <div className="st-card-head">
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <span className="st-lab-badge">{lab.code}</span>
                      <div>
                        <h3 className="st-card-title">{lab.labName}</h3>
                        <p className="st-card-sub">
                          {lab.approved} / {lab.total} Approved ({lab.pct}%)
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="st-table-wrap">
                    <table className="st-table">
                      <thead>
                        <tr>
                          <th>No.</th>
                          <th>Experiment Title</th>
                          <th>Date</th>
                          <th>Status</th>
                          <th style={{ textAlign: "right" }}>Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {lab.experiments.map((exp) => {
                          const statusKey = exp.my_status || "not_started";
                          return (
                            <tr key={exp.id}>
                              <td>
                                <strong>Exp {String(exp.number).padStart(2, "0")}</strong>
                              </td>
                              <td>
                                <div style={{ fontWeight: 600, color: "var(--primary)" }}>
                                  {exp.title}
                                </div>
                                <div className="muted-sm">{exp.aim}</div>
                                {exp.my_faculty_comment && (
                                  <div className="comment-inline" style={{ marginTop: 6 }}>
                                    <strong>Faculty:</strong> {exp.my_faculty_comment}
                                  </div>
                                )}
                              </td>
                              <td className="muted-sm">
                                {exp.experiment_date || "Date not set"}
                              </td>
                              <td>
                                <span className={`status-badge status-${statusKey}`}>
                                  {STATUS_LABELS[statusKey]}
                                </span>
                              </td>
                              <td style={{ textAlign: "right" }}>
                                <button
                                  type="button"
                                  className="st-btn st-btn-primary"
                                  onClick={() => handleOpen(exp.id)}
                                >
                                  {statusKey === "not_started"
                                    ? "Open IDE"
                                    : statusKey === "approved"
                                      ? "View"
                                      : "View / Resubmit"}
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
              ))
            )}
          </>
        )}

        {activeNav === "submissions" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Submissions &amp; Feedback</h2>
                <p className="st-page-sub">
                  Review your submitted experiments, approval status, and faculty remarks.
                </p>
              </div>
              <div className="st-chip-row">
                {[
                  { key: "ALL", label: `All (${submittedExps.length})` },
                  { key: "approved", label: `Approved (${approvedExps.length})` },
                  { key: "submitted", label: `Submitted (${submittedOnlyExps.length})` },
                  { key: "changes_requested", label: `Needs Resubmission (${changesExps.length})` },
                ].map((f) => (
                  <button
                    key={f.key}
                    type="button"
                    className={`st-chip ${submissionFilter === f.key ? "st-chip-active" : ""}`}
                    onClick={() => setSubmissionFilter(f.key)}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            {filteredSubmissions.length === 0 ? (
              <div className="st-card">
                <p className="muted-sm" style={{ margin: 0 }}>
                  No submissions match this filter yet.
                </p>
              </div>
            ) : (
              <div className="st-page-stack" style={{ gap: 12 }}>
                {filteredSubmissions.map((exp) => {
                  const statusKey = exp.my_status;
                  return (
                    <section key={exp.id} className="st-card">
                      <div className="st-card-head" style={{ marginBottom: 8 }}>
                        <div>
                          <span className="exp-number">
                            {exp.lab_name || "Lab"} · Exp {exp.number}
                            {exp.experiment_date ? ` · ${exp.experiment_date}` : ""}
                          </span>
                          <h3 className="st-card-title" style={{ marginTop: 4 }}>
                            {exp.title}
                          </h3>
                        </div>
                        <div className="st-chip-row">
                          <span className={`status-badge status-${statusKey}`}>
                            {STATUS_LABELS[statusKey]}
                          </span>
                          <button
                            type="button"
                            className="st-btn st-btn-primary"
                            onClick={() => handleOpen(exp.id)}
                          >
                            {statusKey === "approved" ? "View Submission" : "Open & Resubmit"}
                          </button>
                        </div>
                      </div>

                      {exp.my_faculty_comment ? (
                        <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                          <strong>Overall Faculty Remarks:</strong> {exp.my_faculty_comment}
                        </div>
                      ) : (
                        <p className="muted-sm" style={{ margin: 0 }}>
                          No faculty remarks added yet.
                        </p>
                      )}
                    </section>
                  );
                })}
              </div>
            )}
          </>
        )}

        {activeNav === "record" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Lab Record PDF Preview</h2>
                <p className="st-page-sub">
                  Verified institutional lab record compiled from approved experiments.
                </p>
              </div>
              <div className="st-chip-row">
                <span className="st-pill st-pill-gold">
                  <span className="material-symbols-outlined">verified</span>
                  {approvedExps.length} / {experiments.length} Approved
                </span>
                <button
                  type="button"
                  className="st-btn st-btn-secondary"
                  onClick={() => window.print()}
                >
                  <span className="material-symbols-outlined">print</span>
                  Print
                </button>
                <button
                  type="button"
                  className="st-btn st-btn-primary"
                  onClick={() => handleDownloadRecord()}
                  disabled={downloading || Boolean(downloadBlockReason)}
                  title={downloadBlockReason || "Download verified lab record PDF"}
                >
                  <span className="material-symbols-outlined">download</span>
                  {downloading ? "Downloading..." : "Download PDF"}
                </button>
              </div>
            </div>

            {downloadBlockReason ? (
              <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                <strong>PDF Export Locked:</strong> {downloadBlockReason}
              </div>
            ) : (
              <div className="st-alert st-alert-success" style={{ marginBottom: 0 }}>
                PDF export ready for {user.reg_no} ({approvedExps.length} approved experiments).
              </div>
            )}

            <div className="st-record-grid">
              <aside className="st-card">
                <div className="st-card-head">
                  <h3 className="st-card-title">Table of Contents</h3>
                  <span className="st-pill st-pill-muted">
                    {approvedExps.length} Included
                  </span>
                </div>
                {experiments.length === 0 ? (
                  <p className="muted-sm">No experiments in current scope.</p>
                ) : (
                  <div className="st-kv-list">
                    {experiments.map((exp) => {
                      const included = exp.my_status === "approved";
                      return (
                        <div key={exp.id} className="st-kv-row">
                          <span className="st-kv-label">
                            Exp {String(exp.number).padStart(2, "0")} · {exp.title}
                          </span>
                          <span className="st-kv-val">
                            {included ? "Included" : "Pending"}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </aside>

              <section className="st-a4-sheet">
                <div className="st-a4-header">
                  <div
                    style={{
                      fontSize: "0.75rem",
                      fontWeight: 700,
                      letterSpacing: "0.08em",
                      textTransform: "uppercase",
                      color: "var(--on-surface-variant)",
                    }}
                  >
                    Autonomous · Nandyal · Est. 1995
                  </div>
                  <h3
                    style={{
                      margin: "6px 0 4px",
                      fontFamily: "var(--font-display)",
                      fontSize: "1.1rem",
                      color: "var(--primary)",
                    }}
                  >
                    RAJEEV GANDHI MEMORIAL COLLEGE OF ENGINEERING &amp; TECHNOLOGY
                  </h3>
                  <div style={{ fontSize: "0.9rem", fontWeight: 600 }}>
                    Department of Computer Science &amp; Engineering (CSE)
                  </div>
                  <div
                    style={{
                      marginTop: 10,
                      fontFamily: "var(--font-display)",
                      fontSize: "1.05rem",
                      fontWeight: 800,
                      color: "var(--primary)",
                      textTransform: "uppercase",
                    }}
                  >
                    Laboratory Record Index
                  </div>
                </div>

                <div className="st-kv-list" style={{ marginBottom: 16 }}>
                  <div className="st-kv-row">
                    <span className="st-kv-label">Student Name</span>
                    <span className="st-kv-val">{user.name}</span>
                  </div>
                  <div className="st-kv-row">
                    <span className="st-kv-label">Roll Number</span>
                    <span className="st-kv-val">{user.reg_no}</span>
                  </div>
                  <div className="st-kv-row">
                    <span className="st-kv-label">Department</span>
                    <span className="st-kv-val">Computer Science &amp; Engineering</span>
                  </div>
                </div>

                <div className="st-table-wrap">
                  <table className="st-table">
                    <thead>
                      <tr>
                        <th>S.No</th>
                        <th>Date</th>
                        <th>Experiment Name</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {approvedExps.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="muted-sm">
                            No approved experiments yet.
                          </td>
                        </tr>
                      ) : (
                        approvedExps.map((exp, idx) => (
                          <tr key={exp.id}>
                            <td>{idx + 1}</td>
                            <td>{exp.experiment_date || "—"}</td>
                            <td>{exp.title}</td>
                            <td>Approved</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            </div>
          </>
        )}

        {activeNav === "archive" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Past Semesters Archive</h2>
                <p className="st-page-sub">
                  Completed semester records are read-only for reference and record downloads.
                </p>
              </div>
              <div className="st-chip-row">
                {ARCHIVED_SEMESTERS.map((sem) => (
                  <button
                    key={sem.id}
                    type="button"
                    className={`st-chip ${archiveSemId === sem.id ? "st-chip-active" : ""}`}
                    onClick={() => setArchiveSemId(sem.id)}
                  >
                    {sem.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
              <strong>Read-Only Archive:</strong> Viewing {activeArchiveSem.label}. Completed
              semester records are locked; submissions and edits are disabled.
            </div>

            <section className="st-card">
              <div className="st-card-head">
                <div>
                  <h3 className="st-card-title">{activeArchiveSem.label}</h3>
                  <p className="st-card-sub">Archived Lab Courses &amp; Submissions</p>
                </div>
                <span className="st-pill st-pill-muted">
                  <span className="material-symbols-outlined">lock</span>
                  Read-Only
                </span>
              </div>
              <p className="muted-sm" style={{ margin: 0 }}>
                No archived semester labs are available for your account yet. Past semester
                records will appear here automatically after semester promotion.
              </p>
            </section>
          </>
        )}

        {activeNav === "account" && <ProfilePasswordView user={user} />}
      </div>
    </DashboardLayout>
  );
}
