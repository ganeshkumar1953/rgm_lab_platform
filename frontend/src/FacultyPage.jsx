import { useCallback, useEffect, useState } from "react";
import DashboardLayout, { ROLE_NAV_ITEMS } from "./components/DashboardLayout.jsx";
import ProfilePasswordView from "./components/ProfilePasswordView.jsx";
import useAutoRefresh from "./useAutoRefresh.js";
import {
  TOKEN_KEY,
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
  not_started: "Not Started",
  submitted: "Submitted",
  approved: "Approved",
  changes_requested: "Changes Requested",
};

function formatDate(isoString) {
  if (!isoString) return "";
  const normalized = isoString.endsWith("Z") ? isoString : `${isoString}Z`;
  return new Date(normalized).toLocaleString();
}

function getLabCode(labName, fallback = "LAB") {
  if (fallback && fallback !== "LAB") return fallback;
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

function escapeCsvCell(value) {
  const str = String(value ?? "");
  if (str.includes(",") || str.includes('"') || str.includes("\n")) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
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

  // Batch 3 UI state: Lab & Experiment Management
  const [expSearch, setExpSearch] = useState("");
  const [expAccessFilter, setExpAccessFilter] = useState("ALL"); // "ALL" | "unlocked" | "locked"
  const [showExpEditor, setShowExpEditor] = useState(true);
  const [editorTab, setEditorTab] = useState("details"); // "details" | "cases"
  // TODO: connect to backend test-cases endpoint when available
  const [draftTestCases, setDraftTestCases] = useState([
    { id: 1, input: "", expected: "" },
  ]);

  // Reschedule / makeup form state
  const [reschedSection, setReschedSection] = useState("");
  const [reschedDate, setReschedDate] = useState("");
  const [reschedStart, setReschedStart] = useState("09:00");
  const [reschedEnd, setReschedEnd] = useState("12:00");
  const [reschedType, setReschedType] = useState("makeup");
  const [reschedNote, setReschedNote] = useState("");

  // Batch 3 UI state: Live Lab View
  const [liveSearch, setLiveSearch] = useState("");
  const [liveStatusFilter, setLiveStatusFilter] = useState("ALL");
  const [liveSectionFilter, setLiveSectionFilter] = useState("ALL");

  // Batch 3 UI state: Review & Grading
  const [reviewStatusFilter, setReviewStatusFilter] = useState("ALL");

  // Batch 3 UI state: Similarity Check Report
  const [simThreshold, setSimThreshold] = useState(70);
  const [simExpFilter, setSimExpFilter] = useState("");
  const [selectedSimPairKey, setSelectedSimPairKey] = useState("");

  // Batch 3 UI state: Marks & Export
  const [marksSearch, setMarksSearch] = useState("");
  const [marksSectionFilter, setMarksSectionFilter] = useState("ALL");

  const loadAll = useCallback(
    async (expFilter = filterExpId, { silent = false } = {}) => {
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
    },
    [filterExpId, reschedSection, selectedLabBatch]
  );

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
      setNotice(
        isUnlocked
          ? "Experiment unlocked for section."
          : "Experiment locked for section."
      );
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

  function handleFilterChange(event) {
    const value = event.target.value;
    setFilterExpId(value);
    loadAll(value);
  }

  // Test case draft helpers (client-side preview only)
  function handleAddTestCase() {
    setDraftTestCases((prev) => [
      ...prev,
      { id: Date.now(), input: "", expected: "" },
    ]);
  }

  function handleUpdateTestCase(id, field, value) {
    setDraftTestCases((prev) =>
      prev.map((tc) => (tc.id === id ? { ...tc, [field]: value } : tc))
    );
  }

  function handleRemoveTestCase(id) {
    setDraftTestCases((prev) => prev.filter((tc) => tc.id !== id));
  }

  // Derived metrics
  const pendingSubs = submissions.filter((s) => s.status === "submitted");
  const pendingCount = pendingSubs.length;
  const approvedCount = submissions.filter((s) => s.status === "approved").length;
  const similarityAlertCount = submissions.filter(
    (s) => s.similar_matches && s.similar_matches.length > 0
  ).length;

  const uniqueBatchNames = Array.from(
    new Set(students.flatMap((stu) => stu.batch_names || []))
  ).sort();

  // Compute average marks per student from loaded submissions
  const marksByRegNo = {};
  for (const sub of submissions) {
    if (sub.marks !== null && sub.marks !== undefined && !Number.isNaN(Number(sub.marks))) {
      if (!marksByRegNo[sub.student_reg_no]) {
        marksByRegNo[sub.student_reg_no] = [];
      }
      marksByRegNo[sub.student_reg_no].push(Number(sub.marks));
    }
  }
  const allGradedMarks = Object.values(marksByRegNo).flat();
  const classAvgMarks = allGradedMarks.length
    ? (allGradedMarks.reduce((a, b) => a + b, 0) / allGradedMarks.length).toFixed(1)
    : "—";

  // Helper: check if an experiment is unlocked for at least one matching section
  function isExpUnlocked(exp) {
    const matching = sections.filter((s) => s.lab_id === exp.lab_id);
    if (matching.length === 0) return true;
    return matching.some((s) => exp.unlock_states?.[s.batch_id] ?? true);
  }

  const filteredExperiments = experiments.filter((exp) => {
    const q = expSearch.trim().toLowerCase();
    const matchesSearch =
      !q ||
      String(exp.number).includes(q) ||
      (exp.title || "").toLowerCase().includes(q) ||
      (exp.aim || "").toLowerCase().includes(q);
    if (!matchesSearch) return false;
    if (expAccessFilter === "unlocked") return isExpUnlocked(exp);
    if (expAccessFilter === "locked") return !isExpUnlocked(exp);
    return true;
  });

  // Live Lab View derived status per student
  const latestSubByRegNo = {};
  for (const sub of submissions) {
    const prev = latestSubByRegNo[sub.student_reg_no];
    if (!prev || String(sub.submitted_at || "") > String(prev.submitted_at || "")) {
      latestSubByRegNo[sub.student_reg_no] = sub;
    }
  }

  const filteredLiveStudents = students.filter((stu) => {
    const q = liveSearch.trim().toLowerCase();
    const matchesSearch =
      !q ||
      (stu.reg_no || "").toLowerCase().includes(q) ||
      (stu.name || "").toLowerCase().includes(q);
    if (!matchesSearch) return false;
    if (
      liveSectionFilter !== "ALL" &&
      !(stu.batch_names || []).includes(liveSectionFilter)
    ) {
      return false;
    }
    const latest = latestSubByRegNo[stu.reg_no];
    const derivedStatus = latest?.status || "not_started";
    if (liveStatusFilter !== "ALL" && derivedStatus !== liveStatusFilter) {
      return false;
    }
    return true;
  });

  // Review & Grading filtered submissions
  const filteredSubmissions = submissions.filter((sub) => {
    if (reviewStatusFilter === "ALL") return true;
    return sub.status === reviewStatusFilter;
  });

  // Similarity Check flagged pairs extracted from submissions.similar_matches
  const flaggedPairs = [];
  for (const sub of submissions) {
    if (!sub.similar_matches || sub.similar_matches.length === 0) continue;
    if (simExpFilter && String(sub.experiment_id) !== simExpFilter) continue;
    for (const match of sub.similar_matches) {
      const pct = Number(match.similarity_percent ?? 0);
      if (pct < simThreshold) continue;
      const peerSub = submissions.find(
        (other) =>
          other.experiment_id === sub.experiment_id &&
          other.student_reg_no === match.student_reg_no
      );
      flaggedPairs.push({
        key: `${sub.id}:${match.student_reg_no}`,
        sub,
        match,
        peerSub,
        pct,
      });
    }
  }
  flaggedPairs.sort((a, b) => b.pct - a.pct);
  const activeSimPair =
    flaggedPairs.find((p) => p.key === selectedSimPairKey) || flaggedPairs[0] || null;

  // Marks & Export filtered students
  const filteredMarksStudents = students.filter((stu) => {
    const q = marksSearch.trim().toLowerCase();
    const matchesSearch =
      !q ||
      (stu.reg_no || "").toLowerCase().includes(q) ||
      (stu.name || "").toLowerCase().includes(q);
    if (!matchesSearch) return false;
    if (
      marksSectionFilter !== "ALL" &&
      !(stu.batch_names || []).includes(marksSectionFilter)
    ) {
      return false;
    }
    return true;
  });

  function handleExportCsv() {
    const header = [
      "Reg. No",
      "Student Name",
      "Section",
      "Email",
      "Submitted",
      "Approved",
      "Total Experiments",
      "Avg Marks",
    ];
    const rows = filteredMarksStudents.map((stu) => {
      const list = marksByRegNo[stu.reg_no] || [];
      const avg = list.length
        ? (list.reduce((a, b) => a + b, 0) / list.length).toFixed(1)
        : "";
      return [
        stu.reg_no,
        stu.name,
        (stu.batch_names || []).join("; "),
        stu.email || "",
        stu.submitted_count,
        stu.approved_count,
        stu.total_experiments,
        avg,
      ]
        .map(escapeCsvCell)
        .join(",");
    });
    const csv = [header.join(","), ...rows].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `faculty_marks_${user.reg_no || "export"}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setNotice("Marks CSV exported.");
  }

  return (
    <DashboardLayout
      pageTitle="Faculty Portal"
      user={user}
      role="faculty"
      navItems={ROLE_NAV_ITEMS.faculty}
      activeNav={activeNav}
      onSelectNav={(key) => {
        setActiveNav(key);
        setNotice("");
        setError("");
      }}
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
        {notice && (
          <div className="st-alert st-alert-success" role="status">
            {notice}
          </div>
        )}

        {/* 1. Faculty Dashboard */}
        {activeNav === "home" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Welcome, {user.name}</h2>
                <p className="st-page-sub">
                  Faculty Evaluation &amp; Lab Overview · {user.reg_no} · Dept. of CSE
                </p>
              </div>
              <div className="st-chip-row">
                <button
                  type="button"
                  className="st-btn st-btn-secondary"
                  onClick={() => {
                    setActiveNav("labs");
                    setShowExpEditor(true);
                  }}
                >
                  <span className="material-symbols-outlined">add</span>
                  New Experiment
                </button>
                <button
                  type="button"
                  className="st-btn st-btn-primary"
                  onClick={() => setActiveNav("approvals")}
                >
                  <span className="material-symbols-outlined">fact_check</span>
                  Review Queue ({pendingCount})
                </button>
              </div>
            </div>

            <div className="st-kpi-grid">
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Assigned Sections</div>
                  <div className="st-kpi-value">{sections.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">groups</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Pending Review</div>
                  <div className="st-kpi-value">{pendingCount}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">pending_actions</span>
                </span>
              </div>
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
                  <div className="st-kpi-label">Similarity Alerts</div>
                  <div className="st-kpi-value">{similarityAlertCount}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">warning</span>
                </span>
              </div>
            </div>

            <section className="st-card">
              <div className="st-card-head">
                <div>
                  <h3 className="st-card-title">Assigned Lab Sections</h3>
                  <p className="st-card-sub">
                    {sections.length} section(s) · {students.length} enrolled student(s)
                  </p>
                </div>
              </div>

              {sections.length === 0 ? (
                <p className="muted-sm" style={{ margin: 0 }}>
                  No lab sections are currently assigned to your account.
                </p>
              ) : (
                <div className="st-labs-grid">
                  {sections.map((sec) => {
                    const secExps = experiments.filter((e) => e.lab_id === sec.lab_id);
                    const secExpIds = new Set(secExps.map((e) => e.id));
                    const secPending = pendingSubs.filter((s) =>
                      secExpIds.has(s.experiment_id)
                    ).length;
                    const secCode = getLabCode(sec.lab_name, sec.lab_code);
                    return (
                      <div key={`${sec.lab_id}:${sec.batch_id}`} className="st-lab-card">
                        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                          <span className="st-lab-badge">{secCode}</span>
                          <div style={{ minWidth: 0 }}>
                            <div
                              style={{
                                fontWeight: 700,
                                color: "var(--primary)",
                                fontSize: "0.95rem",
                              }}
                            >
                              {sec.lab_name}
                            </div>
                            <div className="muted-sm">
                              {sec.batch_name}
                              {sec.is_substitute ? " · Substitute" : ""}
                            </div>
                          </div>
                        </div>

                        <div className="st-chip-row">
                          <span className="st-pill st-pill-muted">
                            {secExps.length} Exp
                          </span>
                          <span className="st-pill st-pill-gold">
                            {secPending} Pending
                          </span>
                          {sec.is_substitute && (
                            <span className="st-pill st-pill-navy">Substitute</span>
                          )}
                        </div>

                        <div style={{ display: "flex", gap: 8 }}>
                          <button
                            type="button"
                            className="st-btn st-btn-primary st-btn-sm"
                            style={{ flex: 1 }}
                            onClick={() => setActiveNav("labs")}
                          >
                            Manage
                          </button>
                          <button
                            type="button"
                            className="st-btn st-btn-secondary st-btn-sm"
                            style={{ flex: 1 }}
                            onClick={() => {
                              setLiveSectionFilter(sec.batch_name);
                              setActiveNav("live");
                            }}
                          >
                            Live View
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            <div className="st-dash-split">
              <section className="st-card">
                <div className="st-card-head">
                  <div>
                    <h3 className="st-card-title">Pending Grading Queue</h3>
                    <p className="st-card-sub">
                      Showing up to 6 submissions awaiting review
                    </p>
                  </div>
                  <button
                    type="button"
                    className="st-link-btn"
                    onClick={() => setActiveNav("approvals")}
                  >
                    View all
                  </button>
                </div>

                {pendingSubs.length === 0 ? (
                  <p className="muted-sm" style={{ margin: 0 }}>
                    All caught up — no submissions are waiting for review.
                  </p>
                ) : (
                  <div className="st-kv-list">
                    {pendingSubs.slice(0, 6).map((sub) => (
                      <div
                        key={sub.id}
                        className="st-kv-row"
                        style={{ alignItems: "center" }}
                      >
                        <div style={{ minWidth: 0 }}>
                          <div style={{ fontWeight: 600, color: "var(--primary)" }}>
                            {sub.student_name} ({sub.student_reg_no})
                          </div>
                          <div className="muted-sm">
                            Exp {sub.experiment_number}: {sub.experiment_title} ·{" "}
                            {formatDate(sub.submitted_at)}
                          </div>
                        </div>
                        <button
                          type="button"
                          className="st-btn st-btn-secondary st-btn-sm"
                          onClick={() => {
                            setFilterExpId(String(sub.experiment_id));
                            setReviewStatusFilter("submitted");
                            setActiveNav("approvals");
                            loadAll(String(sub.experiment_id));
                          }}
                        >
                          Review
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="st-card">
                <div className="st-card-head">
                  <div>
                    <h3 className="st-card-title">Recent Schedule Overrides</h3>
                    <p className="st-card-sub">Makeup &amp; rescheduled sessions</p>
                  </div>
                </div>
                {reschedules.length === 0 ? (
                  <p className="muted-sm" style={{ margin: 0 }}>
                    No schedule overrides recorded yet.
                  </p>
                ) : (
                  <div className="st-kv-list">
                    {reschedules.slice(0, 6).map((r) => (
                      <div key={r.id} className="st-kv-row" style={{ display: "block" }}>
                        <div style={{ fontWeight: 600, color: "var(--primary)" }}>
                          {r.override_date} ({r.start_time}–{r.end_time})
                        </div>
                        <div className="muted-sm">
                          {r.override_type}
                          {r.note ? ` — ${r.note}` : ""}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          </>
        )}

        {/* 2. Lab & Experiment Management + Experiment Editor & Test Cases */}
        {activeNav === "labs" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Lab &amp; Experiment Management</h2>
                <p className="st-page-sub">
                  Create experiments, manage dates, unlock/lock sections, and schedule makeup labs.
                </p>
              </div>
              <button
                type="button"
                className="st-btn st-btn-primary"
                onClick={() => setShowExpEditor((v) => !v)}
              >
                <span className="material-symbols-outlined">
                  {showExpEditor ? "expand_less" : "add"}
                </span>
                {showExpEditor ? "Hide Editor" : "New Experiment"}
              </button>
            </div>

            {showExpEditor && (
              <section className="st-card">
                <div className="st-card-head">
                  <div>
                    <h3 className="st-card-title">Experiment Editor</h3>
                    <p className="st-card-sub">
                      Create a new experiment manually or upload a reference file (.txt, .md, .py).
                    </p>
                  </div>
                </div>

                <div className="st-subtab-row" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={editorTab === "details"}
                    className={`st-subtab ${editorTab === "details" ? "st-subtab-active" : ""}`}
                    onClick={() => setEditorTab("details")}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 17 }}>
                      description
                    </span>
                    Problem &amp; Details
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={editorTab === "cases"}
                    className={`st-subtab ${editorTab === "cases" ? "st-subtab-active" : ""}`}
                    onClick={() => setEditorTab("cases")}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 17 }}>
                      fact_check
                    </span>
                    Test Cases (Preview)
                  </button>
                </div>

                {editorTab === "details" ? (
                  <form onSubmit={handleCreateExperiment} className="st-form-grid">
                    {sections.length > 1 && (
                      <div className="st-field st-form-grid-full">
                        <label className="st-field-label" htmlFor="exp-scope">
                          Lab / Section
                        </label>
                        <select
                          id="exp-scope"
                          className="st-select-light"
                          value={selectedLabBatch}
                          onChange={(e) => setSelectedLabBatch(e.target.value)}
                          required
                        >
                          <option value="">Select section...</option>
                          {sections.map((s) => (
                            <option
                              key={`${s.lab_id}:${s.batch_id}`}
                              value={`${s.lab_id}:${s.batch_id}`}
                            >
                              {s.lab_name} — {s.batch_name}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    <div className="st-field">
                      <label className="st-field-label" htmlFor="exp-number">
                        Experiment Number
                      </label>
                      <input
                        id="exp-number"
                        type="number"
                        min="1"
                        className="st-input-light"
                        value={number}
                        onChange={(e) => setNumber(e.target.value)}
                        placeholder="e.g. 3"
                        required
                      />
                    </div>

                    <div className="st-field">
                      <label className="st-field-label" htmlFor="exp-date">
                        Experiment Date
                      </label>
                      <input
                        id="exp-date"
                        type="date"
                        className="st-input-light"
                        value={experimentDate}
                        onChange={(e) => setExperimentDate(e.target.value)}
                        required
                      />
                    </div>

                    <div className="st-field">
                      <label className="st-field-label" htmlFor="exp-title">
                        Title
                      </label>
                      <input
                        id="exp-title"
                        type="text"
                        className="st-input-light"
                        value={title}
                        onChange={(e) => setTitle(e.target.value)}
                        placeholder="Experiment title"
                        required
                      />
                    </div>

                    <div className="st-field">
                      <label className="st-field-label" htmlFor="exp-file">
                        Reference File (optional, .txt/.md/.py)
                      </label>
                      <input
                        id="exp-file"
                        type="file"
                        accept=".txt,.md,.py"
                        className="st-input-light"
                        onChange={(e) => setExpFile(e.target.files?.[0] || null)}
                      />
                    </div>

                    <div className="st-field st-form-grid-full">
                      <label className="st-field-label" htmlFor="exp-aim">
                        Aim
                      </label>
                      <textarea
                        id="exp-aim"
                        rows={2}
                        className="st-textarea-light"
                        value={aim}
                        onChange={(e) => setAim(e.target.value)}
                        placeholder="Objective of the experiment"
                        required
                      />
                    </div>

                    <div className="st-field st-form-grid-full">
                      <label className="st-field-label" htmlFor="exp-desc">
                        Description
                      </label>
                      <textarea
                        id="exp-desc"
                        rows={3}
                        className="st-textarea-light"
                        value={description}
                        onChange={(e) => setDescription(e.target.value)}
                        placeholder="Problem details and expected output"
                        required
                      />
                    </div>

                    <div className="st-field st-form-grid-full">
                      <label className="st-field-label" htmlFor="exp-algo">
                        Algorithm
                      </label>
                      <textarea
                        id="exp-algo"
                        rows={4}
                        className="st-textarea-light"
                        value={algorithm}
                        onChange={(e) => setAlgorithm(e.target.value)}
                        placeholder="Step-by-step algorithm"
                        required
                      />
                    </div>

                    <div className="st-form-grid-full" style={{ display: "flex", justifyContent: "flex-end" }}>
                      <button
                        type="submit"
                        className="st-btn st-btn-primary"
                        disabled={creating}
                      >
                        <span className="material-symbols-outlined">save</span>
                        {creating ? "Creating..." : "Create Experiment"}
                      </button>
                    </div>
                  </form>
                ) : (
                  <div className="st-page-stack" style={{ gap: 12 }}>
                    <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                      Test cases are currently a client-side draft preview. Connect the
                      backend test-cases endpoint in <code>api.js</code> to persist automated
                      grading cases.
                    </div>
                    {draftTestCases.map((tc, idx) => (
                      <div key={tc.id} className="st-form-grid">
                        <div className="st-field">
                          <label className="st-field-label">
                            Case {idx + 1} — Sample Input
                          </label>
                          <textarea
                            className="st-textarea-light"
                            rows={2}
                            value={tc.input}
                            onChange={(e) =>
                              handleUpdateTestCase(tc.id, "input", e.target.value)
                            }
                            placeholder="stdin input..."
                          />
                        </div>
                        <div className="st-field">
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <label className="st-field-label">
                              Case {idx + 1} — Expected Output
                            </label>
                            {draftTestCases.length > 1 && (
                              <button
                                type="button"
                                className="st-link-btn"
                                onClick={() => handleRemoveTestCase(tc.id)}
                              >
                                Remove
                              </button>
                            )}
                          </div>
                          <textarea
                            className="st-textarea-light"
                            rows={2}
                            value={tc.expected}
                            onChange={(e) =>
                              handleUpdateTestCase(tc.id, "expected", e.target.value)
                            }
                            placeholder="expected stdout..."
                          />
                        </div>
                      </div>
                    ))}
                    <div>
                      <button
                        type="button"
                        className="st-btn st-btn-secondary st-btn-sm"
                        onClick={handleAddTestCase}
                      >
                        <span className="material-symbols-outlined">add</span>
                        Add Test Case
                      </button>
                    </div>
                  </div>
                )}
              </section>
            )}

            <section className="st-card">
              <div className="st-card-head">
                <div>
                  <h3 className="st-card-title">
                    Experiments ({filteredExperiments.length})
                  </h3>
                  <p className="st-card-sub">
                    Manage experiment dates and per-section lock/unlock state.
                  </p>
                </div>
                <div className="st-chip-row">
                  <input
                    type="search"
                    className="st-input-light"
                    style={{ width: 220 }}
                    placeholder="Search experiments..."
                    value={expSearch}
                    onChange={(e) => setExpSearch(e.target.value)}
                  />
                  {[
                    { key: "ALL", label: `All (${experiments.length})` },
                    { key: "unlocked", label: "Unlocked" },
                    { key: "locked", label: "Locked" },
                  ].map((f) => (
                    <button
                      key={f.key}
                      type="button"
                      className={`st-chip ${expAccessFilter === f.key ? "st-chip-active" : ""}`}
                      onClick={() => setExpAccessFilter(f.key)}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              </div>

              {filteredExperiments.length === 0 ? (
                <p className="muted-sm" style={{ margin: 0 }}>
                  No experiments match the current filter.
                </p>
              ) : (
                <div className="st-table-wrap">
                  <table className="st-table">
                    <thead>
                      <tr>
                        <th>Exp #</th>
                        <th>Title &amp; Aim</th>
                        <th>Date</th>
                        <th>Section Access</th>
                        <th>Submissions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredExperiments.map((exp) => {
                        const matchingSections = sections.filter(
                          (s) => s.lab_id === exp.lab_id
                        );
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
                            </td>
                            <td>
                              <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                                <input
                                  id={`date-${exp.id}`}
                                  type="date"
                                  className="st-input-light"
                                  style={{ width: 150, padding: "6px 8px" }}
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
                                  className="st-btn st-btn-secondary st-btn-sm"
                                  onClick={() => handleSaveDate(exp.id)}
                                >
                                  Save Date
                                </button>
                                {!exp.experiment_date && (
                                  <span className="status-badge status-changes_requested">
                                    Date missing
                                  </span>
                                )}
                              </div>
                            </td>
                            <td>
                              {matchingSections.length === 0 ? (
                                <span className="muted-sm">—</span>
                              ) : (
                                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                                  {matchingSections.map((s) => {
                                    const isUnlocked =
                                      exp.unlock_states?.[s.batch_id] ?? true;
                                    return (
                                      <div
                                        key={s.batch_id}
                                        style={{
                                          display: "flex",
                                          gap: 6,
                                          alignItems: "center",
                                          flexWrap: "wrap",
                                        }}
                                      >
                                        <span className="muted-sm">{s.batch_name}:</span>
                                        <span
                                          className={`status-badge ${
                                            isUnlocked
                                              ? "status-approved"
                                              : "status-changes_requested"
                                          }`}
                                        >
                                          {isUnlocked ? "Unlocked" : "Locked"}
                                        </span>
                                        <button
                                          type="button"
                                          className={`st-btn st-btn-sm ${
                                            isUnlocked
                                              ? "st-btn-secondary"
                                              : "st-btn-primary"
                                          }`}
                                          disabled={isUnlocked}
                                          onClick={() =>
                                            handleToggleUnlock(exp.id, s.batch_id, true)
                                          }
                                        >
                                          Unlock
                                        </button>
                                        <button
                                          type="button"
                                          className={`st-btn st-btn-sm ${
                                            !isUnlocked
                                              ? "st-btn-secondary"
                                              : "st-btn-warn"
                                          }`}
                                          disabled={!isUnlocked}
                                          onClick={() =>
                                            handleToggleUnlock(exp.id, s.batch_id, false)
                                          }
                                        >
                                          Lock
                                        </button>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </td>
                            <td>
                              <span className="st-pill st-pill-muted">
                                {exp.submission_count ?? 0}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {sections.length > 0 && (
              <section className="st-card">
                <div className="st-card-head">
                  <div>
                    <h3 className="st-card-title">Reschedule / Makeup Session</h3>
                    <p className="st-card-sub">
                      Override timetable slots for holidays or makeup lab sessions.
                    </p>
                  </div>
                </div>
                <form onSubmit={handleCreateReschedule} className="st-form-grid">
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="resched-sec">
                      Section
                    </label>
                    <select
                      id="resched-sec"
                      className="st-select-light"
                      value={reschedSection}
                      onChange={(e) => setReschedSection(e.target.value)}
                    >
                      {sections.map((s) => (
                        <option
                          key={`${s.lab_id}:${s.batch_id}`}
                          value={`${s.lab_id}:${s.batch_id}`}
                        >
                          {s.lab_code} — {s.batch_name}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="st-field">
                    <label className="st-field-label" htmlFor="resched-date">
                      Date
                    </label>
                    <input
                      id="resched-date"
                      type="date"
                      className="st-input-light"
                      value={reschedDate}
                      onChange={(e) => setReschedDate(e.target.value)}
                      required
                    />
                  </div>

                  <div className="st-field">
                    <label className="st-field-label" htmlFor="resched-start">
                      Start Time
                    </label>
                    <input
                      id="resched-start"
                      type="time"
                      className="st-input-light"
                      value={reschedStart}
                      onChange={(e) => setReschedStart(e.target.value)}
                      required
                    />
                  </div>

                  <div className="st-field">
                    <label className="st-field-label" htmlFor="resched-end">
                      End Time
                    </label>
                    <input
                      id="resched-end"
                      type="time"
                      className="st-input-light"
                      value={reschedEnd}
                      onChange={(e) => setReschedEnd(e.target.value)}
                      required
                    />
                  </div>

                  <div className="st-field">
                    <label className="st-field-label" htmlFor="resched-type">
                      Type
                    </label>
                    <select
                      id="resched-type"
                      className="st-select-light"
                      value={reschedType}
                      onChange={(e) => setReschedType(e.target.value)}
                    >
                      <option value="makeup">Makeup</option>
                      <option value="rescheduled">Rescheduled</option>
                      <option value="cancelled">Cancelled</option>
                    </select>
                  </div>

                  <div className="st-field">
                    <label className="st-field-label" htmlFor="resched-note">
                      Reason / Note
                    </label>
                    <input
                      id="resched-note"
                      type="text"
                      className="st-input-light"
                      value={reschedNote}
                      onChange={(e) => setReschedNote(e.target.value)}
                      placeholder="e.g. Holiday makeup lab"
                    />
                  </div>

                  <div className="st-form-grid-full">
                    <button type="submit" className="st-btn st-btn-primary">
                      <span className="material-symbols-outlined">event</span>
                      Save Schedule Override
                    </button>
                  </div>
                </form>

                {reschedules.length > 0 && (
                  <div className="st-kv-list" style={{ marginTop: 14 }}>
                    {reschedules.slice(0, 6).map((r) => (
                      <div key={r.id} className="st-kv-row">
                        <span className="st-kv-label">
                          {r.override_date} ({r.start_time}–{r.end_time})
                        </span>
                        <span className="st-kv-val">
                          {r.override_type}
                          {r.note ? ` — ${r.note}` : ""}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}
          </>
        )}

        {/* 3. Live Lab View */}
        {activeNav === "live" && (
          <>
            {/* TODO: connect to real-time live session telemetry endpoint when available */}
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Live Lab View</h2>
                <p className="st-page-sub">
                  Monitor student progress and latest submission status across assigned sections.
                </p>
              </div>
              <span className="st-pill st-pill-gold">
                <span className="material-symbols-outlined">sensors</span>
                Auto-refreshing every 5s
              </span>
            </div>

            <section className="st-card">
              <div className="st-card-head">
                <div className="st-chip-row">
                  <input
                    type="search"
                    className="st-input-light"
                    style={{ width: 220 }}
                    placeholder="Search roll no. or name..."
                    value={liveSearch}
                    onChange={(e) => setLiveSearch(e.target.value)}
                  />
                  {uniqueBatchNames.length > 1 && (
                    <select
                      className="st-select-light"
                      style={{ width: 170 }}
                      value={liveSectionFilter}
                      onChange={(e) => setLiveSectionFilter(e.target.value)}
                    >
                      <option value="ALL">All Sections</option>
                      {uniqueBatchNames.map((b) => (
                        <option key={b} value={b}>
                          {b}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
                <div className="st-chip-row">
                  {[
                    { key: "ALL", label: `All (${students.length})` },
                    { key: "approved", label: "Approved" },
                    { key: "submitted", label: "Submitted" },
                    { key: "changes_requested", label: "Changes Req." },
                    { key: "not_started", label: "Not Started" },
                  ].map((f) => (
                    <button
                      key={f.key}
                      type="button"
                      className={`st-chip ${liveStatusFilter === f.key ? "st-chip-active" : ""}`}
                      onClick={() => setLiveStatusFilter(f.key)}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              </div>

              {filteredLiveStudents.length === 0 ? (
                <p className="muted-sm" style={{ margin: 0 }}>
                  No students match the current live view filters.
                </p>
              ) : (
                <div className="st-live-grid">
                  {filteredLiveStudents.map((stu) => {
                    const latest = latestSubByRegNo[stu.reg_no];
                    const statusKey = latest?.status || "not_started";
                    const pct = stu.total_experiments
                      ? Math.round((stu.approved_count / stu.total_experiments) * 100)
                      : 0;
                    return (
                      <div key={stu.id} className="st-lab-card">
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                          <div style={{ minWidth: 0 }}>
                            <div
                              style={{
                                fontFamily: "var(--font-mono)",
                                fontWeight: 700,
                                color: "var(--primary)",
                                fontSize: "0.86rem",
                              }}
                            >
                              {stu.reg_no}
                            </div>
                            <div style={{ fontWeight: 600, fontSize: "0.94rem" }}>
                              {stu.name}
                            </div>
                            <div className="muted-sm">
                              {(stu.batch_names || []).join(", ") || "—"}
                            </div>
                          </div>
                          <span className={`status-badge status-${statusKey}`}>
                            {STATUS_LABELS[statusKey]}
                          </span>
                        </div>

                        <div>
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              fontSize: "0.78rem",
                              marginBottom: 5,
                              color: "var(--on-surface-variant)",
                            }}
                          >
                            <span>Approved Progress</span>
                            <strong>
                              {stu.approved_count} / {stu.total_experiments} ({pct}%)
                            </strong>
                          </div>
                          <div className="st-progress-track">
                            <div
                              className="st-progress-fill"
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        </div>

                        <div className="muted-sm">
                          {latest
                            ? `Latest: Exp ${latest.experiment_number} · ${formatDate(latest.submitted_at)}`
                            : "No submissions yet"}
                        </div>

                        <button
                          type="button"
                          className="st-btn st-btn-secondary st-btn-sm"
                          disabled={!latest}
                          onClick={() => {
                            if (latest) {
                              setFilterExpId(String(latest.experiment_id));
                              setReviewStatusFilter("ALL");
                              setActiveNav("approvals");
                              loadAll(String(latest.experiment_id));
                            }
                          }}
                        >
                          <span className="material-symbols-outlined">code</span>
                          Inspect
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </>
        )}

        {/* 4. Submission Review & Grading */}
        {activeNav === "approvals" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Submission Review &amp; Grading</h2>
                <p className="st-page-sub">
                  {submissions.length} submission(s) · {pendingCount} pending · {approvedCount} approved
                </p>
              </div>
              <div className="st-chip-row">
                <select
                  className="st-select-light"
                  style={{ width: 240 }}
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
            </div>

            <div className="st-chip-row">
              {[
                { key: "ALL", label: `All (${submissions.length})` },
                { key: "submitted", label: `Pending (${pendingCount})` },
                { key: "approved", label: `Approved (${approvedCount})` },
                {
                  key: "changes_requested",
                  label: `Changes Requested (${
                    submissions.filter((s) => s.status === "changes_requested").length
                  })`,
                },
              ].map((f) => (
                <button
                  key={f.key}
                  type="button"
                  className={`st-chip ${reviewStatusFilter === f.key ? "st-chip-active" : ""}`}
                  onClick={() => setReviewStatusFilter(f.key)}
                >
                  {f.label}
                </button>
              ))}
            </div>

            {filteredSubmissions.length === 0 ? (
              <div className="st-card">
                <p className="muted-sm" style={{ margin: 0 }}>
                  No submissions match the selected filters.
                </p>
              </div>
            ) : (
              <div className="st-page-stack" style={{ gap: 16 }}>
                {filteredSubmissions.map((sub) => (
                  <article key={sub.id} className="st-card">
                    <div className="st-card-head">
                      <div>
                        <span className="exp-number">
                          Exp {sub.experiment_number}: {sub.experiment_title}
                        </span>
                        <h3 className="st-card-title" style={{ marginTop: 4 }}>
                          {sub.student_name} ({sub.student_reg_no})
                        </h3>
                        <p className="st-card-sub">
                          Submitted: {formatDate(sub.submitted_at)}
                          {sub.marks !== null && sub.marks !== undefined
                            ? ` · Marks: ${sub.marks}/100`
                            : ""}
                        </p>
                      </div>
                      <span className={`status-badge status-${sub.status}`}>
                        {STATUS_LABELS[sub.status]}
                      </span>
                    </div>

                    {sub.similar_matches && sub.similar_matches.length > 0 && (
                      <div className="st-alert st-alert-info" role="alert">
                        <strong>Similar-code warning:</strong>{" "}
                        {sub.similar_matches
                          .map((m) => `${m.student_reg_no} (${m.similarity_percent}%)`)
                          .join(", ")}
                      </div>
                    )}

                    <div className="st-review-layout">
                      <div className="st-page-stack" style={{ gap: 12 }}>
                        <div>
                          <div className="st-field-label" style={{ marginBottom: 6 }}>
                            Submitted Code
                          </div>
                          <pre className="st-code-block">{sub.code}</pre>
                        </div>

                        <div>
                          <div className="st-field-label" style={{ marginBottom: 6 }}>
                            Server Output (Exit code: {sub.exit_code})
                          </div>
                          <div className="st-output-panel-light">
                            {sub.output && (
                              <pre style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                                {sub.output}
                              </pre>
                            )}
                            {sub.stderr && (
                              <pre
                                style={{
                                  margin: 0,
                                  whiteSpace: "pre-wrap",
                                  color: "#b91c1c",
                                }}
                              >
                                {sub.stderr}
                              </pre>
                            )}
                            {!sub.output && !sub.stderr && (
                              <span className="muted-sm">(No output)</span>
                            )}
                          </div>
                        </div>

                        <div>
                          <div className="st-field-label" style={{ marginBottom: 4 }}>
                            Student Result / Conclusion
                          </div>
                          <p style={{ margin: 0, fontSize: "0.9rem" }}>{sub.result}</p>
                        </div>
                      </div>

                      <div className="st-card" style={{ padding: 16, background: "var(--surface)" }}>
                        <h4
                          className="st-card-title"
                          style={{ fontSize: "0.95rem", marginBottom: 12 }}
                        >
                          Evaluation &amp; Decision
                        </h4>
                        <div className="st-page-stack" style={{ gap: 12 }}>
                          <div className="st-field">
                            <label className="st-field-label" htmlFor={`marks-${sub.id}`}>
                              Marks (0–100)
                            </label>
                            <input
                              id={`marks-${sub.id}`}
                              type="number"
                              min="0"
                              max="100"
                              className="st-input-light"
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

                          <div className="st-field">
                            <label className="st-field-label" htmlFor={`comment-${sub.id}`}>
                              Faculty Feedback
                            </label>
                            <textarea
                              id={`comment-${sub.id}`}
                              rows={4}
                              className="st-textarea-light"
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

                          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                            <button
                              type="button"
                              className="st-btn st-btn-success st-btn-sm"
                              onClick={() => handleReview(sub.id, "approved")}
                            >
                              <span className="material-symbols-outlined">check_circle</span>
                              Approve
                            </button>
                            <button
                              type="button"
                              className="st-btn st-btn-warn st-btn-sm"
                              onClick={() => handleReview(sub.id, "changes_requested")}
                            >
                              <span className="material-symbols-outlined">
                                assignment_return
                              </span>
                              Request Changes
                            </button>
                            {sub.status === "approved" && (
                              <button
                                type="button"
                                className="st-btn st-btn-secondary st-btn-sm"
                                onClick={() => handleReopen(sub.id)}
                              >
                                <span className="material-symbols-outlined">lock_open</span>
                                Reopen
                              </button>
                            )}
                            <button
                              type="button"
                              className="st-btn st-btn-secondary st-btn-sm"
                              onClick={() => handleToggleMarkLogs(sub.id)}
                            >
                              <span className="material-symbols-outlined">history</span>
                              {markLogsBySub[sub.id] ? "Hide Mark Log" : "Mark Log"}
                            </button>
                          </div>

                          {markLogsBySub[sub.id] && (
                            <div
                              className="st-kv-list"
                              style={{
                                borderTop: "1px solid var(--outline-variant)",
                                paddingTop: 8,
                              }}
                            >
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
                    </div>
                  </article>
                ))}
              </div>
            )}
          </>
        )}

        {/* 5. Similarity Check Report */}
        {activeNav === "similarity" && (
          <>
            {/* TODO: connect to dedicated batch similarity-scan endpoint when added to api.js */}
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Similarity Check Report</h2>
                <p className="st-page-sub">
                  Inspect flagged code-similarity pairs derived from loaded student submissions.
                </p>
              </div>
              <div className="st-chip-row">
                <select
                  className="st-select-light"
                  style={{ width: 220 }}
                  value={simExpFilter}
                  onChange={(e) => setSimExpFilter(e.target.value)}
                >
                  <option value="">All experiments</option>
                  {experiments.map((exp) => (
                    <option key={exp.id} value={String(exp.id)}>
                      Exp {exp.number}: {exp.title}
                    </option>
                  ))}
                </select>
                {[70, 85].map((t) => (
                  <button
                    key={t}
                    type="button"
                    className={`st-chip ${simThreshold === t ? "st-chip-active" : ""}`}
                    onClick={() => setSimThreshold(t)}
                  >
                    &ge; {t}%
                  </button>
                ))}
              </div>
            </div>

            {flaggedPairs.length === 0 ? (
              <section className="st-card">
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span className="material-symbols-outlined" style={{ color: "#166534" }}>
                    verified_user
                  </span>
                  <div>
                    <div style={{ fontWeight: 700, color: "var(--primary)" }}>
                      No flagged pairs at or above {simThreshold}%
                    </div>
                    <p className="muted-sm" style={{ margin: "2px 0 0" }}>
                      Loaded submissions show no similarity matches above this threshold.
                      Dedicated batch AST scanning will be enabled once the backend scan
                      endpoint is added.
                    </p>
                  </div>
                </div>
              </section>
            ) : (
              <div className="st-review-layout">
                <section className="st-card">
                  <div className="st-card-head">
                    <h3 className="st-card-title">
                      Flagged Pairs ({flaggedPairs.length})
                    </h3>
                  </div>
                  <div className="st-page-stack" style={{ gap: 8 }}>
                    {flaggedPairs.map((pair) => (
                      <button
                        key={pair.key}
                        type="button"
                        className={`st-sim-pair-btn ${
                          activeSimPair?.key === pair.key ? "st-sim-pair-btn-active" : ""
                        }`}
                        onClick={() => setSelectedSimPairKey(pair.key)}
                      >
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: 8,
                          }}
                        >
                          <strong>
                            {pair.sub.student_reg_no} vs {pair.match.student_reg_no}
                          </strong>
                          <span className="st-pill st-pill-gold">{pair.pct}% Match</span>
                        </div>
                        <div className="muted-sm" style={{ marginTop: 4 }}>
                          Exp {pair.sub.experiment_number}: {pair.sub.experiment_title}
                        </div>
                      </button>
                    ))}
                  </div>
                </section>

                {activeSimPair && (
                  <section className="st-card">
                    <div className="st-card-head">
                      <div>
                        <h3 className="st-card-title">
                          {activeSimPair.sub.student_reg_no} vs{" "}
                          {activeSimPair.match.student_reg_no}
                        </h3>
                        <p className="st-card-sub">
                          Exp {activeSimPair.sub.experiment_number}:{" "}
                          {activeSimPair.sub.experiment_title} · {activeSimPair.pct}% similarity
                        </p>
                      </div>
                      <button
                        type="button"
                        className="st-btn st-btn-warn st-btn-sm"
                        onClick={() =>
                          handleReview(activeSimPair.sub.id, "changes_requested")
                        }
                      >
                        <span className="material-symbols-outlined">
                          assignment_return
                        </span>
                        Request Resubmission
                      </button>
                    </div>

                    <div className="st-compare-grid">
                      <div>
                        <div className="st-field-label" style={{ marginBottom: 6 }}>
                          {activeSimPair.sub.student_name} (
                          {activeSimPair.sub.student_reg_no})
                        </div>
                        <pre className="st-code-block">{activeSimPair.sub.code}</pre>
                      </div>
                      <div>
                        <div className="st-field-label" style={{ marginBottom: 6 }}>
                          {activeSimPair.peerSub?.student_name || "Matched Student"} (
                          {activeSimPair.match.student_reg_no})
                        </div>
                        {activeSimPair.peerSub?.code ? (
                          <pre className="st-code-block">
                            {activeSimPair.peerSub.code}
                          </pre>
                        ) : (
                          <div className="st-output-panel-light muted-sm">
                            Matched submission code is outside the current experiment
                            filter. Select &ldquo;All experiments&rdquo; on Approvals to
                            inspect both sides.
                          </div>
                        )}
                      </div>
                    </div>
                  </section>
                )}
              </div>
            )}
          </>
        )}

        {/* 6. Marks & Export */}
        {activeNav === "students" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Marks &amp; Export</h2>
                <p className="st-page-sub">
                  Consolidated student progress, average marks, CSV export, and lab records.
                </p>
              </div>
              <button
                type="button"
                className="st-btn st-btn-primary"
                onClick={handleExportCsv}
                disabled={filteredMarksStudents.length === 0}
              >
                <span className="material-symbols-outlined">download</span>
                Export CSV
              </button>
            </div>

            <div className="st-kpi-grid">
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Total Students</div>
                  <div className="st-kpi-value">{students.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">groups</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Total Submissions</div>
                  <div className="st-kpi-value">{submissions.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">upload_file</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Approved Submissions</div>
                  <div className="st-kpi-value">{approvedCount}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">verified</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Average Marks</div>
                  <div className="st-kpi-value">{classAvgMarks}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">analytics</span>
                </span>
              </div>
            </div>

            <section className="st-card">
              <div className="st-card-head">
                <h3 className="st-card-title">
                  Students ({filteredMarksStudents.length})
                </h3>
                <div className="st-chip-row">
                  <input
                    type="search"
                    className="st-input-light"
                    style={{ width: 220 }}
                    placeholder="Search roll no. or name..."
                    value={marksSearch}
                    onChange={(e) => setMarksSearch(e.target.value)}
                  />
                  {uniqueBatchNames.length > 1 && (
                    <select
                      className="st-select-light"
                      style={{ width: 170 }}
                      value={marksSectionFilter}
                      onChange={(e) => setMarksSectionFilter(e.target.value)}
                    >
                      <option value="ALL">All Sections</option>
                      {uniqueBatchNames.map((b) => (
                        <option key={b} value={b}>
                          {b}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              </div>

              {filteredMarksStudents.length === 0 ? (
                <p className="muted-sm" style={{ margin: 0 }}>
                  No students match the current filter.
                </p>
              ) : (
                <div className="st-table-wrap">
                  <table className="st-table">
                    <thead>
                      <tr>
                        <th>Reg. No</th>
                        <th>Student</th>
                        <th>Section</th>
                        <th>Email</th>
                        <th>Submitted</th>
                        <th>Approved</th>
                        <th>Avg Marks</th>
                        <th style={{ textAlign: "right" }}>Record</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredMarksStudents.map((stu) => {
                        const list = marksByRegNo[stu.reg_no] || [];
                        const avg = list.length
                          ? (list.reduce((a, b) => a + b, 0) / list.length).toFixed(1)
                          : "—";
                        return (
                          <tr key={stu.id}>
                            <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>
                              {stu.reg_no}
                            </td>
                            <td>{stu.name}</td>
                            <td>{(stu.batch_names || []).join(", ") || "—"}</td>
                            <td className="muted-sm">{stu.email || "—"}</td>
                            <td>{stu.submitted_count}</td>
                            <td>
                              {stu.approved_count}/{stu.total_experiments}
                            </td>
                            <td>
                              <strong>{avg}</strong>
                            </td>
                            <td style={{ textAlign: "right" }}>
                              <button
                                type="button"
                                className="st-btn st-btn-secondary st-btn-sm"
                                onClick={() => handleDownloadStudentRecord(stu)}
                              >
                                <span className="material-symbols-outlined">
                                  picture_as_pdf
                                </span>
                                Download Record
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}

        {/* 7. Profile & Password */}
        {activeNav === "account" && <ProfilePasswordView user={user} />}
      </div>
    </DashboardLayout>
  );
}
