import { useCallback, useEffect, useState } from "react";
import DashboardLayout from "./components/DashboardLayout.jsx";
import { HeroBanner } from "./PortalShell.jsx";
import {
  TOKEN_KEY,
  changePassword,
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
  { key: "home", label: "Home" },
  { key: "labs", label: "Labs" },
  { key: "submissions", label: "Submissions" },
  { key: "account", label: "Account" },
];

export default function StudentPage({ user, onLogout }) {
  const [activeNav, setActiveNav] = useState("labs");
  const [experiments, setExperiments] = useState([]);
  const [sessionStatus, setSessionStatus] = useState(null);
  const [selectedExperiment, setSelectedExperiment] = useState(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");

  // Account password change state
  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [pwMsg, setPwMsg] = useState("");
  const [pwError, setPwError] = useState("");
  const [changingPw, setChangingPw] = useState(false);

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
  const submittedExps = experiments.filter((exp) => exp.my_status && exp.my_status !== "not_started");
  const changesExps = experiments.filter((exp) => exp.my_status === "changes_requested");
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

  const initials = (user.name || user.reg_no || "S")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");

  return (
    <DashboardLayout
      pageTitle="Student Portal"
      user={user}
      role="student"
      navItems={NAV_ITEMS}
      activeNav={activeNav}
      onSelectNav={setActiveNav}
      onLogout={onLogout}
    >
          {error && <div className="error">{error}</div>}

          {activeNav === "home" && (
            <>
              <HeroBanner
                badge="Student Portal"
                title={`Welcome, ${user.name}`}
                subtitle={`Registration No. ${user.reg_no}`}
                asideLabel="Lab Session"
                asideTitle={sessionStatus?.open_labs?.length ? sessionStatus.open_labs[0].lab_name : "No active session"}
                asideSub={sessionStatus?.open_labs?.length ? `Period ends at ${sessionStatus.open_labs[0].end_time}` : "Labs open during timetabled periods"}
              />
              {sessionStatus?.timetable_configured && (
                <div className="session-banner">
                  {sessionStatus.is_holiday && sessionStatus.open_labs.length === 0 ? (
                    <span>
                      Holiday today ({sessionStatus.holiday_name}). Regular labs are closed.
                    </span>
                  ) : sessionStatus.open_labs.length > 0 ? (
                    <span>
                      Active lab:{" "}
                      <strong>
                        {sessionStatus.open_labs.map((s) => `${s.lab_name} (${s.batch_name})`).join(", ")}
                      </strong>{" "}
                      · Period ends at {sessionStatus.open_labs[0].end_time}
                    </span>
                  ) : (
                    <span>No active timetabled lab session right now.</span>
                  )}
                </div>
              )}

              <div className="home-grid">
                <div className="stat-card">
                  <div className="stat-value">{experiments.length}</div>
                  <div className="stat-label">Unlocked Experiments</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{submittedExps.length}</div>
                  <div className="stat-label">Submitted</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{changesExps.length}</div>
                  <div className="stat-label">Changes Requested</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{approvedExps.length}</div>
                  <div className="stat-label">Approved</div>
                </div>
              </div>
            </>
          )}

          {activeNav === "labs" && (() => {
            const labGroupsMap = new Map();
            for (const exp of experiments) {
              const key = exp.lab_id ?? "other";
              if (!labGroupsMap.has(key)) {
                labGroupsMap.set(key, {
                  labId: exp.lab_id,
                  label: exp.lab_code && exp.lab_name ? `${exp.lab_code} — ${exp.lab_name}` : exp.lab_name || exp.lab_code || "Lab Experiments",
                  exps: [],
                });
              }
              labGroupsMap.get(key).exps.push(exp);
            }
            const labGroups = Array.from(labGroupsMap.values()).map((g) => ({
              ...g,
              exps: [...g.exps].sort((a, b) => a.number - b.number),
            }));

            return (
              <>
                <h2 className="section-title">Lab Experiments</h2>
                {loading && <p className="muted-sm">Loading experiments...</p>}
                {!loading && experiments.length === 0 && (
                  <p className="muted-sm">
                    {sessionStatus?.timetable_configured && sessionStatus.open_labs.length === 0
                      ? "No active timetabled lab session is open right now."
                      : "No unlocked experiments available yet."}
                  </p>
                )}

                {labGroups.map((group) => {
                  const gApproved = group.exps.filter((e) => e.my_status === "approved");
                  const gMissingDates = gApproved.filter((e) => !e.experiment_date);
                  let blockReason = "";
                  if (gApproved.length === 0) {
                    blockReason = "At least one approved experiment is required.";
                  } else if (gApproved.length < group.exps.length) {
                    blockReason = `All ${group.exps.length} lab experiments must be approved (${gApproved.length}/${group.exps.length}).`;
                  } else if (gMissingDates.length > 0) {
                    blockReason = `Missing experiment date for Exp ${gMissingDates.map((e) => e.number).join(", ")}.`;
                  }
                  return (
                    <section key={String(group.labId)} style={{ marginBottom: "1.5rem" }}>
                      <div className="toolbar-row">
                        <h3 className="section-title" style={{ marginBottom: 0 }}>{group.label}</h3>
                        <div className="item-actions">
                          {blockReason && <span className="muted-sm">{blockReason}</span>}
                          <button
                            type="button"
                            className="primary-sm-btn"
                            onClick={() => handleDownloadRecord(group.labId)}
                            disabled={downloading || loading || Boolean(blockReason)}
                            title={blockReason || "Download your lab record PDF"}
                          >
                            {downloading ? "Downloading..." : "Download Record"}
                          </button>
                        </div>
                      </div>
                      <div className="item-list">
                        {group.exps.map((exp) => {
                          const statusKey = exp.my_status || "not_started";
                          return (
                            <div key={exp.id} className="item-card">
                              <div className="item-card-top">
                                <div>
                                  <span className="exp-number">
                                    Exp {exp.number}
                                    {exp.experiment_date ? ` · ${exp.experiment_date}` : " · Date not set"}
                                  </span>
                                  <h3 className="item-title">{exp.title}</h3>
                                  <p className="item-desc">{exp.aim}</p>
                                  {exp.my_faculty_comment && (
                                    <div className="comment-inline">
                                      <strong>Faculty comment:</strong> {exp.my_faculty_comment}
                                    </div>
                                  )}
                                </div>
                                <div className="item-actions">
                                  <span className={`status-badge status-${statusKey}`}>
                                    {STATUS_LABELS[statusKey]}
                                  </span>
                                  <button
                                    type="button"
                                    className="primary-sm-btn"
                                    onClick={() => handleOpen(exp.id)}
                                  >
                                    {statusKey === "not_started"
                                      ? "Open"
                                      : statusKey === "approved"
                                        ? "View"
                                        : "View / Resubmit"}
                                  </button>
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </section>
                  );
                })}
              </>
            );
          })()}

          {activeNav === "submissions" && (
            <>
              <h2 className="section-title">My Submissions</h2>
              {submittedExps.length === 0 ? (
                <p className="muted-sm">You have not submitted any experiments yet.</p>
              ) : (
                <div className="item-list">
                  {submittedExps.map((exp) => {
                    const statusKey = exp.my_status;
                    return (
                      <div key={exp.id} className="item-card">
                        <div className="item-card-top">
                          <div>
                            <span className="exp-number">
                              Exp {exp.number}
                              {exp.experiment_date ? ` · ${exp.experiment_date}` : ""}
                            </span>
                            <h3 className="item-title">{exp.title}</h3>
                            {exp.my_faculty_comment && (
                              <div className="comment-inline">
                                <strong>Faculty comment:</strong> {exp.my_faculty_comment}
                              </div>
                            )}
                          </div>
                          <div className="item-actions">
                            <span className={`status-badge status-${statusKey}`}>
                              {STATUS_LABELS[statusKey]}
                            </span>
                            <button
                              type="button"
                              className="primary-sm-btn"
                              onClick={() => handleOpen(exp.id)}
                            >
                              {statusKey === "approved" ? "View" : "Open"}
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </>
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
                  <span className="info-label">Registration No.</span>
                  <span className="info-value">{user.reg_no}</span>
                </div>
                {user.email && (
                  <div className="info-row">
                    <span className="info-label">College Email</span>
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
                    <label htmlFor="acct-cur-pw">Current Password</label>
                    <input
                      id="acct-cur-pw"
                      type="password"
                      value={currentPw}
                      onChange={(e) => setCurrentPw(e.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="acct-new-pw">New Password</label>
                    <input
                      id="acct-new-pw"
                      type="password"
                      value={newPw}
                      onChange={(e) => setNewPw(e.target.value)}
                      placeholder="At least 10 characters"
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="acct-conf-pw">Confirm New Password</label>
                    <input
                      id="acct-conf-pw"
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
