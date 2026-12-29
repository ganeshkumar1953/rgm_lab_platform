import { useEffect, useState } from "react";
import { TOKEN_KEY, downloadRecord, fetchExperiment, fetchExperiments } from "./api.js";
import LabPage from "./LabPage.jsx";

const STATUS_LABELS = {
  not_started: "Not Started",
  submitted: "Submitted",
  approved: "Approved",
  changes_requested: "Changes Requested",
};

export default function StudentPage({ user, onLogout }) {
  const [experiments, setExperiments] = useState([]);
  const [selectedExperiment, setSelectedExperiment] = useState(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");

  async function loadExperiments() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setLoading(true);
    setError("");
    try {
      const list = await fetchExperiments(token);
      setExperiments(list);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadExperiments();
  }, []);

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
    loadExperiments();
  }

  async function handleDownloadRecord() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setDownloading(true);
    setError("");
    try {
      await downloadRecord(token, user.reg_no);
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
  const missingDateExps = approvedExps.filter((exp) => !exp.experiment_date);
  let downloadBlockReason = "";
  if (!loading && approvedExps.length === 0) {
    downloadBlockReason = "At least one approved experiment is required.";
  } else if (!loading && missingDateExps.length > 0) {
    downloadBlockReason =
      "Missing experiment date for Exp " +
      missingDateExps.map((exp) => exp.number).join(", ") +
      ".";
  }

  return (
    <div className="lab-page">
      <header className="lab-header">
        <div className="lab-brand">
          <span className="lab-title">College Lab Platform</span>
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
        <div className="toolbar-row">
          <h2 className="section-title" style={{ marginBottom: 0 }}>
            Lab Experiments
          </h2>
          <div className="item-actions">
            {downloadBlockReason && (
              <span className="muted-sm">{downloadBlockReason}</span>
            )}
            <button
              type="button"
              className="primary-sm-btn"
              onClick={handleDownloadRecord}
              disabled={downloading || loading || Boolean(downloadBlockReason)}
              title={downloadBlockReason || "Download your lab record PDF"}
            >
              {downloading ? "Downloading..." : "Download Record"}
            </button>
          </div>
        </div>
        {error && <div className="error">{error}</div>}
        {loading && <p className="muted-sm">Loading experiments...</p>}

        {!loading && experiments.length === 0 && (
          <p className="muted-sm">No experiments published yet.</p>
        )}

        <div className="item-list">
          {experiments.map((exp) => {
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
                      {statusKey === "not_started" ? "Open" : "View / Resubmit"}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </main>
    </div>
  );
}
