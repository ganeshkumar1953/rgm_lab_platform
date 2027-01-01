import { useCallback, useEffect, useState } from "react";
import DashboardLayout, { ROLE_NAV_ITEMS } from "./components/DashboardLayout.jsx";
import ProfilePasswordView from "./components/ProfilePasswordView.jsx";
import useAutoRefresh from "./useAutoRefresh.js";
import {
  TOKEN_KEY,
  createAdminAssignment,
  createAdminBatch,
  createAdminHoliday,
  createAdminLab,
  createAdminSubstitute,
  createAdminTimetableSlot,
  createAdminUser,
  deleteAdminHoliday,
  deleteAdminSubstitute,
  deleteAdminTimetableSlot,
  fetchAdminActivityLog,
  fetchAdminAssignments,
  fetchAdminBatches,
  fetchAdminHolidays,
  fetchAdminLabs,
  fetchAdminProgress,
  fetchAdminSubstitutes,
  fetchAdminTimetable,
  fetchAdminUsers,
  importAdminAssignmentsFile,
  importAdminRoster,
  issueAdminAuthCode,
} from "./api.js";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const USER_PAGE_SIZE = 50;

// TODO: connect to backend semester promotion & archive endpoints when added to api.js
const STUB_ARCHIVES = [
  {
    id: "arch-2026-s1",
    term: "2025-26 · Semester I",
    labsCount: 2,
    studentsCount: 431,
    archivedAt: "2026-06-15",
    status: "Read-Only",
  },
];

// TODO: connect to backend system health & queue monitor endpoints when added to api.js
const STUB_CONTAINERS = [
  {
    name: "Python 3.13 ML Runner",
    image: "rgm-python-ml:local",
    limits: "512 MB · 1 CPU · 15s timeout",
    status: "Healthy",
    network: "Disabled (Isolated)",
  },
  {
    name: "C / C++ Runner (Planned)",
    image: "gcc:13-slim",
    limits: "256 MB · 1 CPU · 10s timeout",
    status: "Standby",
    network: "Disabled (Isolated)",
  },
];

const STUB_FAILED_JOBS = [];

// TODO: connect to backend backup/restore endpoints when added to api.js
const INITIAL_STUB_BACKUPS = [
  {
    id: "bk-initial",
    filename: "lab_platform_backup_latest.db",
    size: "—",
    createdAt: "Use backend/backup.py on server",
    status: "Snapshot Reference",
  },
];

function formatDate(isoString) {
  if (!isoString) return "";
  const normalized = isoString.endsWith("Z") ? isoString : `${isoString}Z`;
  return new Date(normalized).toLocaleString();
}

export default function AdminPage({ user, onLogout }) {
  const [activeNav, setActiveNav] = useState("labs");
  const [progress, setProgress] = useState([]);
  const [users, setUsers] = useState([]);
  const [roleFilter, setRoleFilter] = useState("");
  const [userSearch, setUserSearch] = useState("");
  const [userPage, setUserPage] = useState(1);
  const [showAddUser, setShowAddUser] = useState(false);
  const [labs, setLabs] = useState([]);
  const [batches, setBatches] = useState([]);
  const [assignments, setAssignments] = useState([]);
  const [timetable, setTimetable] = useState([]);
  const [holidays, setHolidays] = useState([]);
  const [substitutes, setSubstitutes] = useState([]);
  const [activity, setActivity] = useState([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Academic Structure Manager UI state
  const [structTab, setStructTab] = useState("labs"); // "labs" | "sections" | "assignments" | "progress"
  const [selectedLabFilter, setSelectedLabFilter] = useState(null);
  const [showStructDrawer, setShowStructDrawer] = useState(true);

  // Forms
  const [newUserReg, setNewUserReg] = useState("");
  const [newUserName, setNewUserName] = useState("");
  const [newUserRole, setNewUserRole] = useState("student");
  const [newUserEmail, setNewUserEmail] = useState("");
  const [newUserPhone, setNewUserPhone] = useState("");

  const [labCode, setLabCode] = useState("");
  const [labName, setLabName] = useState("");
  const [batchName, setBatchName] = useState("");
  const [assignFacId, setAssignFacId] = useState("");
  const [assignLabId, setAssignLabId] = useState("");
  const [assignBatchId, setAssignBatchId] = useState("");

  // Bulk Import 3-step stepper state
  const [importMode, setImportMode] = useState("roster"); // "roster" | "assignments"
  const [importStep, setImportStep] = useState(1); // 1 | 2 | 3
  const [rosterFile, setRosterFile] = useState(null);
  const [rosterBatchId, setRosterBatchId] = useState("");
  const [assignFile, setAssignFile] = useState(null);
  const [previewRows, setPreviewRows] = useState([]);
  const [previewHeaders, setPreviewHeaders] = useState([]);
  const [previewWarnings, setPreviewWarnings] = useState([]);
  const [importResult, setImportResult] = useState("");
  const [importing, setImporting] = useState(false);

  // Timetable, Holidays, Substitutes
  const [ttLabId, setTtLabId] = useState("");
  const [ttBatchId, setTtBatchId] = useState("");
  const [ttDay, setTtDay] = useState("0");
  const [ttStart, setTtStart] = useState("09:00");
  const [ttEnd, setTtEnd] = useState("12:00");

  const [holDate, setHolDate] = useState("");
  const [holName, setHolName] = useState("");

  const [subLabId, setSubLabId] = useState("");
  const [subBatchId, setSubBatchId] = useState("");
  const [subFacId, setSubFacId] = useState("");
  const [subDate, setSubDate] = useState("");
  const [subStart, setSubStart] = useState("09:00");
  const [subEnd, setSubEnd] = useState("12:00");
  const [subNote, setSubNote] = useState("");

  // Semester Promotion & Archive 3-step stepper state
  const [promoStep, setPromoStep] = useState(1);
  const [promoTargetTerm, setPromoTargetTerm] = useState("2027-28 · Semester I");
  const [promoConfirmed, setPromoConfirmed] = useState(false);

  // Backups & Audit Log UI state
  const [auditTab, setAuditTab] = useState("audit"); // "audit" | "backups"
  const [activitySearch, setActivitySearch] = useState("");
  const [activitySourceFilter, setActivitySourceFilter] = useState("ALL");
  const [expandedActivityIdx, setExpandedActivityIdx] = useState(null);
  const [stubBackups, setStubBackups] = useState(INITIAL_STUB_BACKUPS);
  const [restoreTarget, setRestoreTarget] = useState(null);

  // Auth Codes
  const [codeRegNo, setCodeRegNo] = useState("");
  const [codePurpose, setCodePurpose] = useState("activation");
  const [issuedCodeInfo, setIssuedCodeInfo] = useState(null);

  const loadAll = useCallback(
    async ({ silent = false } = {}) => {
      const token = localStorage.getItem(TOKEN_KEY);
      if (!token) return;
      if (!silent) setError("");
      try {
        const [prog, usr, lb, bt, asg, tt, hol, sub, act] = await Promise.all([
          fetchAdminProgress(token).catch(() => []),
          fetchAdminUsers(token, roleFilter).catch(() => []),
          fetchAdminLabs(token).catch(() => []),
          fetchAdminBatches(token).catch(() => []),
          fetchAdminAssignments(token).catch(() => []),
          fetchAdminTimetable(token).catch(() => []),
          fetchAdminHolidays(token).catch(() => []),
          fetchAdminSubstitutes(token).catch(() => []),
          fetchAdminActivityLog(token, 60).catch(() => []),
        ]);
        setProgress(prog);
        setUsers(usr);
        setLabs(lb);
        setBatches(bt);
        setAssignments(asg);
        setTimetable(tt);
        setHolidays(hol);
        setSubstitutes(sub);
        setActivity(act);
      } catch (err) {
        if (!silent) setError(err.message);
      }
    },
    [roleFilter]
  );

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useAutoRefresh(() => loadAll({ silent: true }), 5000, true);

  async function handleCreateUser(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminUser(token, {
        reg_no: newUserReg,
        name: newUserName,
        role: newUserRole,
        email: newUserEmail || null,
        phone: newUserPhone || null,
      });
      setNewUserReg("");
      setNewUserName("");
      setNewUserEmail("");
      setNewUserPhone("");
      setNotice("User created.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateLab(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminLab(token, {
        code: labCode,
        name: labName,
        branch: "CSE",
        year: "III",
        semester: "II",
        academic_year: "2026-27",
      });
      setLabCode("");
      setLabName("");
      setNotice("Lab created.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateBatch(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminBatch(token, {
        name: batchName,
        branch: "CSE",
        year: "III",
        semester: "II",
        academic_year: "2026-27",
      });
      setBatchName("");
      setNotice("Section created.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateAssignment(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminAssignment(token, {
        faculty_id: Number(assignFacId),
        lab_id: Number(assignLabId),
        batch_id: Number(assignBatchId),
      });
      setNotice("Faculty assignment saved.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handlePreparePreview() {
    const file = importMode === "roster" ? rosterFile : assignFile;
    if (!file) {
      setError("Please select a CSV or XLSX file first.");
      return;
    }
    setError("");
    setPreviewWarnings([]);
    setPreviewHeaders([]);
    setPreviewRows([]);
    setImportResult("");

    const requiredCols =
      importMode === "roster"
        ? ["reg_no", "name"]
        : ["lab_code", "batch_name"];

    if (file.name.toLowerCase().endsWith(".csv")) {
      try {
        const text = await file.text();
        const lines = text
          .split(/\r?\n/)
          .map((l) => l.trim())
          .filter(Boolean);
        if (lines.length === 0) {
          setPreviewWarnings(["Selected CSV file appears to be empty."]);
        } else {
          const headers = lines[0].split(",").map((h) => h.trim().toLowerCase());
          setPreviewHeaders(headers);
          const rows = lines.slice(1, 11).map((line) =>
            line.split(",").map((c) => c.trim())
          );
          setPreviewRows(rows);
          const missing = requiredCols.filter((col) => !headers.includes(col));
          if (missing.length > 0) {
            setPreviewWarnings([
              `Missing expected column(s): ${missing.join(", ")}`,
            ]);
          }
          if (
            importMode === "assignments" &&
            !headers.includes("faculty_email") &&
            !headers.includes("faculty_reg_no")
          ) {
            setPreviewWarnings((prev) => [
              ...prev,
              "Include faculty_email or faculty_reg_no column.",
            ]);
          }
        }
      } catch {
        setPreviewWarnings(["Could not preview CSV locally; server will validate on import."]);
      }
    } else {
      setPreviewWarnings([
        "Binary XLSX preview is validated server-side upon confirming import.",
      ]);
    }
    setImportStep(2);
  }

  async function handleRosterImport(e) {
    if (e) e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token || !rosterFile) return;
    setError("");
    setNotice("");
    setImporting(true);
    try {
      const res = await importAdminRoster(
        token,
        rosterFile,
        rosterBatchId ? Number(rosterBatchId) : null
      );
      const summary = `Roster imported: ${res.imported_count} imported, ${res.skipped_count} skipped, ${res.failed_count} failed.`;
      setImportResult(summary);
      setNotice(summary);
      setRosterFile(null);
      setImportStep(3);
      await loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setImporting(false);
    }
  }

  async function handleAssignImport(e) {
    if (e) e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token || !assignFile) return;
    setError("");
    setNotice("");
    setImporting(true);
    try {
      const res = await importAdminAssignmentsFile(token, assignFile);
      const summary = `Assignments imported: ${res.created} created, ${res.skipped} skipped, ${res.failed} failed.`;
      setImportResult(summary);
      setNotice(summary);
      setAssignFile(null);
      setImportStep(3);
      await loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setImporting(false);
    }
  }

  async function handleCreateTimetable(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminTimetableSlot(token, {
        lab_id: Number(ttLabId),
        batch_id: Number(ttBatchId),
        day_of_week: Number(ttDay),
        start_time: ttStart,
        end_time: ttEnd,
      });
      setNotice("Timetable slot added.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateHoliday(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminHoliday(token, { holiday_date: holDate, name: holName });
      setHolDate("");
      setHolName("");
      setNotice("Holiday added.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateSubstitute(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      await createAdminSubstitute(token, {
        lab_id: Number(subLabId),
        batch_id: Number(subBatchId),
        substitute_faculty_id: Number(subFacId),
        override_date: subDate,
        start_time: subStart,
        end_time: subEnd,
        note: subNote,
      });
      setSubNote("");
      setNotice("Substitute assigned.");
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleIssueCode(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
    setNotice("");
    try {
      const res = await issueAdminAuthCode(token, codeRegNo, codePurpose);
      setIssuedCodeInfo(res);
      setNotice("One-time code generated.");
    } catch (err) {
      setError(err.message);
    }
  }

  function handleTriggerStubBackup() {
    // TODO: connect to backend POST /admin/backups endpoint when added to api.js
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    setStubBackups((prev) => [
      {
        id: `bk-${Date.now()}`,
        filename: `lab_platform_${stamp}.db`,
        size: "Pending API",
        createdAt: new Date().toLocaleString(),
        status: "Stub Preview",
      },
      ...prev,
    ]);
    setNotice(
      "Backup preview queued. Run backend/backup.py on the server to create a real SQLite snapshot until the backup API is connected."
    );
  }

  const facultyList = users.filter((u) => u.role === "faculty");
  const searchLower = userSearch.trim().toLowerCase();
  const filteredUsers = searchLower
    ? users.filter(
        (u) =>
          (u.reg_no || "").toLowerCase().includes(searchLower) ||
          (u.name || "").toLowerCase().includes(searchLower) ||
          (u.email || "").toLowerCase().includes(searchLower) ||
          (u.phone || "").toLowerCase().includes(searchLower)
      )
    : users;
  const totalUserPages = Math.max(1, Math.ceil(filteredUsers.length / USER_PAGE_SIZE));
  const safeUserPage = Math.min(userPage, totalUserPages);
  const pagedUsers = filteredUsers.slice(
    (safeUserPage - 1) * USER_PAGE_SIZE,
    safeUserPage * USER_PAGE_SIZE
  );

  const visibleAssignments = selectedLabFilter
    ? assignments.filter((a) => a.lab_id === selectedLabFilter)
    : assignments;
  const visibleProgress = selectedLabFilter
    ? progress.filter((p) => p.lab_id === selectedLabFilter)
    : progress;

  const activitySources = Array.from(
    new Set(activity.map((item) => item.source).filter(Boolean))
  ).sort();
  const filteredActivity = activity.filter((item) => {
    if (activitySourceFilter !== "ALL" && item.source !== activitySourceFilter) {
      return false;
    }
    const q = activitySearch.trim().toLowerCase();
    if (!q) return true;
    return (
      (item.title || "").toLowerCase().includes(q) ||
      (item.actor || "").toLowerCase().includes(q) ||
      (item.detail || "").toLowerCase().includes(q) ||
      (item.source || "").toLowerCase().includes(q)
    );
  });

  const activeFile = importMode === "roster" ? rosterFile : assignFile;

  return (
    <DashboardLayout
      pageTitle="Admin Portal"
      user={user}
      role="admin"
      navItems={ROLE_NAV_ITEMS.admin}
      activeNav={activeNav}
      onSelectNav={(key) => {
        setActiveNav(key);
        setNotice("");
        setError("");
      }}
      onLogout={onLogout}
      headerRight={
        <span className="st-pill st-pill-gold">
          <span className="material-symbols-outlined">shield_person</span>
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

        {/* 1. Academic Structure Manager */}
        {activeNav === "labs" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Academic Structure Manager</h2>
                <p className="st-page-sub">
                  Manage CSE laboratories, sections, faculty assignments, and active progress.
                </p>
              </div>
              <button
                type="button"
                className="st-btn st-btn-primary"
                onClick={() => setShowStructDrawer((v) => !v)}
              >
                <span className="material-symbols-outlined">
                  {showStructDrawer ? "expand_less" : "add"}
                </span>
                {showStructDrawer ? "Hide Create Panel" : "Create / Assign"}
              </button>
            </div>

            <div className="st-kpi-grid">
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Labs</div>
                  <div className="st-kpi-value">{labs.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">science</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Sections</div>
                  <div className="st-kpi-value">{batches.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">groups</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Faculty Assignments</div>
                  <div className="st-kpi-value">{assignments.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">assignment_ind</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Active Progress Rows</div>
                  <div className="st-kpi-value">{progress.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">analytics</span>
                </span>
              </div>
            </div>

            <div className="st-tree-layout">
              <aside className="st-card st-tree-panel">
                <div className="st-tree-group-label">Dept. of CSE</div>
                <button
                  type="button"
                  className={`st-tree-item ${selectedLabFilter === null ? "st-tree-item-active" : ""}`}
                  onClick={() => setSelectedLabFilter(null)}
                >
                  <span>All Labs &amp; Sections</span>
                  <span>{labs.length}</span>
                </button>
                <div className="st-tree-group-label">Laboratories</div>
                {labs.length === 0 ? (
                  <p className="muted-sm" style={{ padding: "4px 8px" }}>
                    No labs created yet.
                  </p>
                ) : (
                  labs.map((lab) => {
                    const count = assignments.filter((a) => a.lab_id === lab.id).length;
                    return (
                      <div key={lab.id}>
                        <button
                          type="button"
                          className={`st-tree-item ${
                            selectedLabFilter === lab.id ? "st-tree-item-active" : ""
                          }`}
                          onClick={() => setSelectedLabFilter(lab.id)}
                        >
                          <span>
                            {lab.code} · {lab.name}
                          </span>
                          <span>{count}</span>
                        </button>
                      </div>
                    );
                  })
                )}
                <div className="st-tree-group-label">Sections</div>
                {batches.map((b) => (
                  <div key={b.id} className="st-tree-item st-tree-item-child">
                    <span>{b.name}</span>
                    <span className="muted-sm">Sem {b.semester || "II"}</span>
                  </div>
                ))}
              </aside>

              <div className="st-page-stack" style={{ gap: 16 }}>
                <section className="st-card">
                  <div className="st-subtab-row" role="tablist">
                    {[
                      { key: "labs", label: `Labs (${labs.length})` },
                      { key: "sections", label: `Sections (${batches.length})` },
                      {
                        key: "assignments",
                        label: `Assignments (${visibleAssignments.length})`,
                      },
                      {
                        key: "progress",
                        label: `Section Progress (${visibleProgress.length})`,
                      },
                    ].map((t) => (
                      <button
                        key={t.key}
                        type="button"
                        role="tab"
                        aria-selected={structTab === t.key}
                        className={`st-subtab ${structTab === t.key ? "st-subtab-active" : ""}`}
                        onClick={() => setStructTab(t.key)}
                      >
                        {t.label}
                      </button>
                    ))}
                  </div>

                  {structTab === "labs" && (
                    <div className="st-table-wrap">
                      <table className="st-table">
                        <thead>
                          <tr>
                            <th>Code</th>
                            <th>Lab Name</th>
                            <th>Branch / Year</th>
                            <th>Semester</th>
                            <th>Academic Year</th>
                          </tr>
                        </thead>
                        <tbody>
                          {labs.map((l) => (
                            <tr key={l.id}>
                              <td>
                                <strong>{l.code}</strong>
                              </td>
                              <td>{l.name}</td>
                              <td>
                                {l.branch || "CSE"} · {l.year || "III"}
                              </td>
                              <td>{l.semester || "II"}</td>
                              <td>{l.academic_year || "2026-27"}</td>
                            </tr>
                          ))}
                          {labs.length === 0 && (
                            <tr>
                              <td colSpan={5} className="muted-sm">
                                No labs configured yet.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {structTab === "sections" && (
                    <div className="st-table-wrap">
                      <table className="st-table">
                        <thead>
                          <tr>
                            <th>Section / Batch</th>
                            <th>Branch / Year</th>
                            <th>Semester</th>
                            <th>Academic Year</th>
                          </tr>
                        </thead>
                        <tbody>
                          {batches.map((b) => (
                            <tr key={b.id}>
                              <td>
                                <strong>{b.name}</strong>
                              </td>
                              <td>
                                {b.branch || "CSE"} · {b.year || "III"}
                              </td>
                              <td>{b.semester || "II"}</td>
                              <td>{b.academic_year || "2026-27"}</td>
                            </tr>
                          ))}
                          {batches.length === 0 && (
                            <tr>
                              <td colSpan={4} className="muted-sm">
                                No sections configured yet.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {structTab === "assignments" && (
                    <div className="st-table-wrap">
                      <table className="st-table">
                        <thead>
                          <tr>
                            <th>Lab</th>
                            <th>Section</th>
                            <th>Faculty</th>
                            <th>Faculty ID</th>
                          </tr>
                        </thead>
                        <tbody>
                          {visibleAssignments.map((a) => (
                            <tr key={a.id}>
                              <td>
                                <strong>{a.lab_code}</strong>
                              </td>
                              <td>{a.batch_name}</td>
                              <td>{a.faculty_name}</td>
                              <td style={{ fontFamily: "var(--font-mono)" }}>
                                {a.faculty_reg_no}
                              </td>
                            </tr>
                          ))}
                          {visibleAssignments.length === 0 && (
                            <tr>
                              <td colSpan={4} className="muted-sm">
                                No faculty assignments for this selection.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {structTab === "progress" && (
                    <div className="st-table-wrap">
                      <table className="st-table">
                        <thead>
                          <tr>
                            <th>Lab</th>
                            <th>Section</th>
                            <th>Students</th>
                            <th>Experiments</th>
                            <th>Submitted</th>
                            <th>Approved</th>
                            <th>Changes Req.</th>
                          </tr>
                        </thead>
                        <tbody>
                          {visibleProgress.map((row) => (
                            <tr key={`${row.lab_id}:${row.batch_id}`}>
                              <td>
                                <strong>{row.lab_code}</strong> · {row.lab_name}
                              </td>
                              <td>{row.batch_name}</td>
                              <td>{row.student_count}</td>
                              <td>{row.experiment_count}</td>
                              <td>{row.submitted_count}</td>
                              <td>{row.approved_count}</td>
                              <td>{row.changes_requested_count}</td>
                            </tr>
                          ))}
                          {visibleProgress.length === 0 && (
                            <tr>
                              <td colSpan={7} className="muted-sm">
                                No active lab sections yet.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                {showStructDrawer && (
                  <div className="st-compare-grid">
                    <section className="st-card">
                      <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                        Create Lab &amp; Section
                      </h3>
                      <form
                        onSubmit={handleCreateLab}
                        className="st-page-stack"
                        style={{ gap: 10, marginBottom: 18 }}
                      >
                        <div className="st-field">
                          <label className="st-field-label" htmlFor="lab-c">
                            Lab Code
                          </label>
                          <input
                            id="lab-c"
                            className="st-input-light"
                            value={labCode}
                            onChange={(e) => setLabCode(e.target.value)}
                            placeholder="e.g. ML"
                            required
                          />
                        </div>
                        <div className="st-field">
                          <label className="st-field-label" htmlFor="lab-n">
                            Lab Name
                          </label>
                          <input
                            id="lab-n"
                            className="st-input-light"
                            value={labName}
                            onChange={(e) => setLabName(e.target.value)}
                            placeholder="Machine Learning"
                            required
                          />
                        </div>
                        <button type="submit" className="st-btn st-btn-primary st-btn-sm">
                          Create Lab
                        </button>
                      </form>

                      <form
                        onSubmit={handleCreateBatch}
                        className="st-page-stack"
                        style={{ gap: 10 }}
                      >
                        <div className="st-field">
                          <label className="st-field-label" htmlFor="bat-n">
                            Section / Batch Name
                          </label>
                          <input
                            id="bat-n"
                            className="st-input-light"
                            value={batchName}
                            onChange={(e) => setBatchName(e.target.value)}
                            placeholder="e.g. CSE-A"
                            required
                          />
                        </div>
                        <button type="submit" className="st-btn st-btn-secondary st-btn-sm">
                          Create Section
                        </button>
                      </form>
                    </section>

                    <section className="st-card">
                      <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                        Assign Faculty to Section
                      </h3>
                      <form
                        onSubmit={handleCreateAssignment}
                        className="st-page-stack"
                        style={{ gap: 10 }}
                      >
                        <div className="st-field">
                          <label className="st-field-label" htmlFor="asg-f">
                            Faculty
                          </label>
                          <select
                            id="asg-f"
                            className="st-select-light"
                            value={assignFacId}
                            onChange={(e) => setAssignFacId(e.target.value)}
                            required
                          >
                            <option value="">Select faculty</option>
                            {facultyList.map((f) => (
                              <option key={f.id} value={f.id}>
                                {f.name} ({f.reg_no})
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="st-field">
                          <label className="st-field-label" htmlFor="asg-l">
                            Lab
                          </label>
                          <select
                            id="asg-l"
                            className="st-select-light"
                            value={assignLabId}
                            onChange={(e) => setAssignLabId(e.target.value)}
                            required
                          >
                            <option value="">Select lab</option>
                            {labs.map((l) => (
                              <option key={l.id} value={l.id}>
                                {l.code} — {l.name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="st-field">
                          <label className="st-field-label" htmlFor="asg-b">
                            Section
                          </label>
                          <select
                            id="asg-b"
                            className="st-select-light"
                            value={assignBatchId}
                            onChange={(e) => setAssignBatchId(e.target.value)}
                            required
                          >
                            <option value="">Select section</option>
                            {batches.map((b) => (
                              <option key={b.id} value={b.id}>
                                {b.name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <button type="submit" className="st-btn st-btn-primary st-btn-sm">
                          Assign Faculty
                        </button>
                      </form>
                    </section>
                  </div>
                )}
              </div>
            </div>
          </>
        )}

        {/* 2. User Management */}
        {activeNav === "users" && (
          <>
            {/* TODO: connect to user status toggle / edit endpoint when added to api.js */}
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">User Management</h2>
                <p className="st-page-sub">
                  {filteredUsers.length}
                  {filteredUsers.length !== users.length ? ` of ${users.length}` : ""} user(s)
                  across students, faculty, and admins.
                </p>
              </div>
              <button
                type="button"
                className="st-btn st-btn-primary"
                onClick={() => setShowAddUser((v) => !v)}
              >
                <span className="material-symbols-outlined">person_add</span>
                {showAddUser ? "Hide Add User" : "Add User"}
              </button>
            </div>

            {showAddUser && (
              <section className="st-card">
                <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                  Create User Account
                </h3>
                <form onSubmit={handleCreateUser} className="st-form-grid">
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="adm-reg">
                      Reg No / Faculty ID
                    </label>
                    <input
                      id="adm-reg"
                      className="st-input-light"
                      value={newUserReg}
                      onChange={(e) => setNewUserReg(e.target.value)}
                      required
                    />
                  </div>
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="adm-name">
                      Full Name
                    </label>
                    <input
                      id="adm-name"
                      className="st-input-light"
                      value={newUserName}
                      onChange={(e) => setNewUserName(e.target.value)}
                      required
                    />
                  </div>
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="adm-role">
                      Role
                    </label>
                    <select
                      id="adm-role"
                      className="st-select-light"
                      value={newUserRole}
                      onChange={(e) => setNewUserRole(e.target.value)}
                    >
                      <option value="student">Student</option>
                      <option value="faculty">Faculty</option>
                    </select>
                  </div>
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="adm-email">
                      Email (optional)
                    </label>
                    <input
                      id="adm-email"
                      className="st-input-light"
                      value={newUserEmail}
                      onChange={(e) => setNewUserEmail(e.target.value)}
                    />
                  </div>
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="adm-phone">
                      Phone (optional)
                    </label>
                    <input
                      id="adm-phone"
                      className="st-input-light"
                      value={newUserPhone}
                      onChange={(e) => setNewUserPhone(e.target.value)}
                    />
                  </div>
                  <div className="st-field" style={{ justifyContent: "flex-end" }}>
                    <button type="submit" className="st-btn st-btn-primary">
                      Create User
                    </button>
                  </div>
                </form>
              </section>
            )}

            <section className="st-card">
              <div className="st-card-head">
                <div className="st-chip-row">
                  <input
                    type="search"
                    className="st-input-light"
                    style={{ width: 250 }}
                    placeholder="Search ID, name, email, phone..."
                    value={userSearch}
                    onChange={(e) => {
                      setUserSearch(e.target.value);
                      setUserPage(1);
                    }}
                  />
                  <select
                    className="st-select-light"
                    style={{ width: 160 }}
                    value={roleFilter}
                    onChange={(e) => {
                      setRoleFilter(e.target.value);
                      setUserPage(1);
                    }}
                  >
                    <option value="">All roles</option>
                    <option value="faculty">Faculty</option>
                    <option value="student">Student</option>
                    <option value="admin">Admin</option>
                  </select>
                </div>
              </div>

              <div className="st-table-wrap">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Name</th>
                      <th>Role</th>
                      <th>Email</th>
                      <th>Phone</th>
                      <th>Status</th>
                      <th style={{ textAlign: "right" }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pagedUsers.map((u) => (
                      <tr key={u.id}>
                        <td style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>
                          {u.reg_no}
                        </td>
                        <td>{u.name}</td>
                        <td>
                          <span className="st-pill st-pill-muted">{u.role}</span>
                        </td>
                        <td className="muted-sm">{u.email || "—"}</td>
                        <td className="muted-sm">{u.phone || "—"}</td>
                        <td>
                          <span className="status-badge status-approved">Active</span>
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="st-btn st-btn-secondary st-btn-sm"
                            onClick={() => {
                              setCodeRegNo(u.reg_no);
                              setCodePurpose("password_reset");
                              setIssuedCodeInfo(null);
                              setActiveNav("codes");
                            }}
                          >
                            Reset Code
                          </button>
                        </td>
                      </tr>
                    ))}
                    {pagedUsers.length === 0 && (
                      <tr>
                        <td colSpan={7} className="muted-sm">
                          No matching users found.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>

              {totalUserPages > 1 && (
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    marginTop: 14,
                    flexWrap: "wrap",
                    gap: 8,
                  }}
                >
                  <span className="muted-sm">
                    Showing {(safeUserPage - 1) * USER_PAGE_SIZE + 1}–
                    {Math.min(safeUserPage * USER_PAGE_SIZE, filteredUsers.length)} of{" "}
                    {filteredUsers.length}
                  </span>
                  <div className="st-chip-row">
                    <button
                      type="button"
                      className="st-btn st-btn-secondary st-btn-sm"
                      disabled={safeUserPage <= 1}
                      onClick={() => setUserPage((p) => Math.max(1, p - 1))}
                    >
                      Prev
                    </button>
                    <span className="muted-sm">
                      Page {safeUserPage} of {totalUserPages}
                    </span>
                    <button
                      type="button"
                      className="st-btn st-btn-secondary st-btn-sm"
                      disabled={safeUserPage >= totalUserPages}
                      onClick={() =>
                        setUserPage((p) => Math.min(totalUserPages, p + 1))
                      }
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </section>
          </>
        )}

        {/* 3. Bulk Import (3-step stepper) */}
        {activeNav === "imports" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Bulk Import</h2>
                <p className="st-page-sub">
                  Upload CSV/XLSX files to import student rosters or faculty assignments.
                </p>
              </div>
              <div className="st-chip-row">
                <button
                  type="button"
                  className={`st-chip ${importMode === "roster" ? "st-chip-active" : ""}`}
                  onClick={() => {
                    setImportMode("roster");
                    setImportStep(1);
                    setPreviewWarnings([]);
                    setPreviewRows([]);
                    setImportResult("");
                  }}
                >
                  Student Roster
                </button>
                <button
                  type="button"
                  className={`st-chip ${importMode === "assignments" ? "st-chip-active" : ""}`}
                  onClick={() => {
                    setImportMode("assignments");
                    setImportStep(1);
                    setPreviewWarnings([]);
                    setPreviewRows([]);
                    setImportResult("");
                  }}
                >
                  Faculty Assignments
                </button>
              </div>
            </div>

            <div className="st-stepper">
              {[
                { num: 1, label: "Upload CSV / XLSX" },
                { num: 2, label: "Validate & Preview" },
                { num: 3, label: "Confirm Import" },
              ].map((s) => (
                <div
                  key={s.num}
                  className={`st-step ${
                    importStep === s.num
                      ? "st-step-active"
                      : importStep > s.num
                        ? "st-step-done"
                        : ""
                  }`}
                >
                  <span className="st-step-num">{s.num}</span>
                  <span>{s.label}</span>
                </div>
              ))}
            </div>

            <section className="st-card">
              {importStep === 1 && (
                <div className="st-page-stack" style={{ gap: 14, maxWidth: 560 }}>
                  <p className="muted-sm" style={{ margin: 0 }}>
                    {importMode === "roster"
                      ? "Required columns: reg_no, name (optional batch column or choose a default section below)."
                      : "Required columns: faculty_email (or faculty_reg_no), lab_code, batch_name."}
                  </p>
                  {importMode === "roster" && (
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="ros-b">
                        Default Section (optional)
                      </label>
                      <select
                        id="ros-b"
                        className="st-select-light"
                        value={rosterBatchId}
                        onChange={(e) => setRosterBatchId(e.target.value)}
                      >
                        <option value="">Use batch column in file</option>
                        {batches.map((b) => (
                          <option key={b.id} value={b.id}>
                            {b.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="imp-file">
                      {importMode === "roster"
                        ? "Student Roster File (.csv, .xlsx)"
                        : "Faculty Assignments File (.csv, .xlsx)"}
                    </label>
                    <input
                      id="imp-file"
                      type="file"
                      accept=".csv,.xlsx"
                      className="st-input-light"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        if (importMode === "roster") setRosterFile(f);
                        else setAssignFile(f);
                      }}
                    />
                  </div>
                  <div>
                    <button
                      type="button"
                      className="st-btn st-btn-primary"
                      disabled={!activeFile}
                      onClick={handlePreparePreview}
                    >
                      Validate &amp; Preview
                    </button>
                  </div>
                </div>
              )}

              {importStep === 2 && (
                <div className="st-page-stack" style={{ gap: 14 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <strong>File: {activeFile?.name}</strong>
                    <span className="st-pill st-pill-gold">
                      {previewWarnings.length === 0 ? "Ready to import" : `${previewWarnings.length} note(s)`}
                    </span>
                  </div>

                  {previewWarnings.map((w, idx) => (
                    <div key={idx} className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                      {w}
                    </div>
                  ))}

                  {previewHeaders.length > 0 && previewRows.length > 0 && (
                    <div className="st-table-wrap">
                      <table className="st-table">
                        <thead>
                          <tr>
                            {previewHeaders.map((h, i) => (
                              <th key={i}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {previewRows.map((row, ri) => (
                            <tr key={ri}>
                              {previewHeaders.map((_, ci) => (
                                <td key={ci}>{row[ci] ?? ""}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <div className="st-chip-row">
                    <button
                      type="button"
                      className="st-btn st-btn-secondary"
                      onClick={() => setImportStep(1)}
                    >
                      Back
                    </button>
                    <button
                      type="button"
                      className="st-btn st-btn-primary"
                      disabled={importing}
                      onClick={
                        importMode === "roster"
                          ? handleRosterImport
                          : handleAssignImport
                      }
                    >
                      {importing ? "Importing..." : "Confirm Import"}
                    </button>
                  </div>
                </div>
              )}

              {importStep === 3 && (
                <div className="st-page-stack" style={{ gap: 12 }}>
                  <div className="st-alert st-alert-success" style={{ marginBottom: 0 }}>
                    {importResult || "Import completed."}
                  </div>
                  <div>
                    <button
                      type="button"
                      className="st-btn st-btn-primary"
                      onClick={() => {
                        setImportStep(1);
                        setImportResult("");
                        setPreviewHeaders([]);
                        setPreviewRows([]);
                        setPreviewWarnings([]);
                      }}
                    >
                      Import Another File
                    </button>
                  </div>
                </div>
              )}
            </section>
          </>
        )}

        {/* 4. Schedule & Holidays */}
        {activeNav === "schedule" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Schedule, Holidays &amp; Substitutes</h2>
                <p className="st-page-sub">
                  Configure weekly lab timetable slots, institutional holidays, and substitute faculty.
                </p>
              </div>
            </div>

            <div className="st-compare-grid">
              <div className="st-page-stack" style={{ gap: 16 }}>
                <section className="st-card">
                  <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                    Add Timetable Slot
                  </h3>
                  <form onSubmit={handleCreateTimetable} className="st-form-grid">
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="tt-l">Lab</label>
                      <select id="tt-l" className="st-select-light" value={ttLabId} onChange={(e) => setTtLabId(e.target.value)} required>
                        <option value="">Select lab</option>
                        {labs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}
                      </select>
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="tt-b">Section</label>
                      <select id="tt-b" className="st-select-light" value={ttBatchId} onChange={(e) => setTtBatchId(e.target.value)} required>
                        <option value="">Select section</option>
                        {batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                      </select>
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="tt-d">Day</label>
                      <select id="tt-d" className="st-select-light" value={ttDay} onChange={(e) => setTtDay(e.target.value)}>
                        {DAYS.map((d, idx) => <option key={d} value={idx}>{d}</option>)}
                      </select>
                    </div>
                    <div className="st-field" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                      <div>
                        <label className="st-field-label" htmlFor="tt-s">Start</label>
                        <input id="tt-s" type="time" className="st-input-light" value={ttStart} onChange={(e) => setTtStart(e.target.value)} required />
                      </div>
                      <div>
                        <label className="st-field-label" htmlFor="tt-e">End</label>
                        <input id="tt-e" type="time" className="st-input-light" value={ttEnd} onChange={(e) => setTtEnd(e.target.value)} required />
                      </div>
                    </div>
                    <div className="st-form-grid-full">
                      <button type="submit" className="st-btn st-btn-primary st-btn-sm">
                        Add Timetable Slot
                      </button>
                    </div>
                  </form>
                </section>

                <section className="st-card">
                  <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                    Add Holiday
                  </h3>
                  <form onSubmit={handleCreateHoliday} className="st-form-grid">
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="hol-d">Holiday Date</label>
                      <input id="hol-d" type="date" className="st-input-light" value={holDate} onChange={(e) => setHolDate(e.target.value)} required />
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="hol-n">Holiday Name</label>
                      <input id="hol-n" className="st-input-light" value={holName} onChange={(e) => setHolName(e.target.value)} required />
                    </div>
                    <div className="st-form-grid-full">
                      <button type="submit" className="st-btn st-btn-primary st-btn-sm">
                        Add Holiday
                      </button>
                    </div>
                  </form>
                </section>

                <section className="st-card">
                  <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                    Assign Substitute Faculty
                  </h3>
                  <form onSubmit={handleCreateSubstitute} className="st-form-grid">
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="sub-l">Lab</label>
                      <select id="sub-l" className="st-select-light" value={subLabId} onChange={(e) => setSubLabId(e.target.value)} required>
                        <option value="">Select lab</option>
                        {labs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}
                      </select>
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="sub-b">Section</label>
                      <select id="sub-b" className="st-select-light" value={subBatchId} onChange={(e) => setSubBatchId(e.target.value)} required>
                        <option value="">Select section</option>
                        {batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                      </select>
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="sub-f">Substitute Faculty</label>
                      <select id="sub-f" className="st-select-light" value={subFacId} onChange={(e) => setSubFacId(e.target.value)} required>
                        <option value="">Select faculty</option>
                        {facultyList.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                      </select>
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="sub-d">Date</label>
                      <input id="sub-d" type="date" className="st-input-light" value={subDate} onChange={(e) => setSubDate(e.target.value)} required />
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="sub-s">Start</label>
                      <input id="sub-s" type="time" className="st-input-light" value={subStart} onChange={(e) => setSubStart(e.target.value)} required />
                    </div>
                    <div className="st-field">
                      <label className="st-field-label" htmlFor="sub-e">End</label>
                      <input id="sub-e" type="time" className="st-input-light" value={subEnd} onChange={(e) => setSubEnd(e.target.value)} required />
                    </div>
                    <div className="st-field st-form-grid-full">
                      <label className="st-field-label" htmlFor="sub-n">Note</label>
                      <input id="sub-n" className="st-input-light" value={subNote} onChange={(e) => setSubNote(e.target.value)} />
                    </div>
                    <div className="st-form-grid-full">
                      <button type="submit" className="st-btn st-btn-primary st-btn-sm">
                        Assign Substitute
                      </button>
                    </div>
                  </form>
                </section>
              </div>

              <section className="st-card">
                <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                  Configured Schedule
                </h3>
                <div className="st-kv-list">
                  {timetable.map((s) => (
                    <div key={`tt-${s.id}`} className="st-kv-row" style={{ alignItems: "center" }}>
                      <span className="muted-sm">
                        <strong>{DAYS[s.day_of_week]}</strong> {s.start_time}–{s.end_time} (Lab #{s.lab_id}, Batch #{s.batch_id})
                      </span>
                      <button
                        type="button"
                        className="st-btn st-btn-secondary st-btn-sm"
                        onClick={() => deleteAdminTimetableSlot(localStorage.getItem(TOKEN_KEY), s.id).then(loadAll)}
                      >
                        Delete
                      </button>
                    </div>
                  ))}
                  {holidays.map((h) => (
                    <div key={`hol-${h.id}`} className="st-kv-row" style={{ alignItems: "center" }}>
                      <span className="muted-sm">
                        <strong>Holiday:</strong> {h.holiday_date} — {h.name}
                      </span>
                      <button
                        type="button"
                        className="st-btn st-btn-secondary st-btn-sm"
                        onClick={() => deleteAdminHoliday(localStorage.getItem(TOKEN_KEY), h.id).then(loadAll)}
                      >
                        Delete
                      </button>
                    </div>
                  ))}
                  {substitutes.map((sub) => (
                    <div key={`sub-${sub.id}`} className="st-kv-row" style={{ alignItems: "center" }}>
                      <span className="muted-sm">
                        <strong>Substitute:</strong> {sub.override_date} ({sub.start_time}–{sub.end_time}) · Faculty #{sub.substitute_faculty_id}
                      </span>
                      <button
                        type="button"
                        className="st-btn st-btn-secondary st-btn-sm"
                        onClick={() => deleteAdminSubstitute(localStorage.getItem(TOKEN_KEY), sub.id).then(loadAll)}
                      >
                        Delete
                      </button>
                    </div>
                  ))}
                  {timetable.length === 0 && holidays.length === 0 && substitutes.length === 0 && (
                    <p className="muted-sm" style={{ margin: 0 }}>
                      No schedule entries configured yet.
                    </p>
                  )}
                </div>
              </section>
            </div>
          </>
        )}

        {/* 5. Semester Promotion & Archive */}
        {activeNav === "promotion" && (
          <>
            {/* TODO: connect to backend semester promotion & archive endpoints when added to api.js */}
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Semester Promotion &amp; Archive</h2>
                <p className="st-page-sub">
                  Roll completed labs into read-only archives and initialize the next semester term.
                </p>
              </div>
              <span className="st-pill st-pill-gold">Preview Workflow</span>
            </div>

            <div className="st-stepper">
              {[
                { num: 1, label: "Target Term" },
                { num: 2, label: "Impact & Archive" },
                { num: 3, label: "Confirm" },
              ].map((s) => (
                <div
                  key={s.num}
                  className={`st-step ${
                    promoStep === s.num
                      ? "st-step-active"
                      : promoStep > s.num
                        ? "st-step-done"
                        : ""
                  }`}
                >
                  <span className="st-step-num">{s.num}</span>
                  <span>{s.label}</span>
                </div>
              ))}
            </div>

            <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
              <strong>Read-Only Archive Warning:</strong> Promoting a semester locks all
              current submissions, grades, and records into an immutable archive. Promotion
              execution will activate once the backend promotion endpoint is connected.
            </div>

            <section className="st-card">
              {promoStep === 1 && (
                <div className="st-page-stack" style={{ gap: 14, maxWidth: 460 }}>
                  <div className="st-field">
                    <label className="st-field-label" htmlFor="promo-term">
                      Next Active Academic Term
                    </label>
                    <input
                      id="promo-term"
                      className="st-input-light"
                      value={promoTargetTerm}
                      onChange={(e) => setPromoTargetTerm(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="st-btn st-btn-primary"
                    onClick={() => setPromoStep(2)}
                  >
                    Review Impact
                  </button>
                </div>
              )}

              {promoStep === 2 && (
                <div className="st-page-stack" style={{ gap: 14 }}>
                  <div className="st-kpi-grid">
                    <div className="st-kpi-card">
                      <div>
                        <div className="st-kpi-label">Labs to Archive</div>
                        <div className="st-kpi-value">{labs.length}</div>
                      </div>
                    </div>
                    <div className="st-kpi-card">
                      <div>
                        <div className="st-kpi-label">Sections</div>
                        <div className="st-kpi-value">{batches.length}</div>
                      </div>
                    </div>
                    <div className="st-kpi-card">
                      <div>
                        <div className="st-kpi-label">Users Affected</div>
                        <div className="st-kpi-value">{users.length}</div>
                      </div>
                    </div>
                    <div className="st-kpi-card">
                      <div>
                        <div className="st-kpi-label">Target Term</div>
                        <div className="st-kpi-value" style={{ fontSize: "1rem" }}>
                          {promoTargetTerm}
                        </div>
                      </div>
                    </div>
                  </div>
                  <div className="st-chip-row">
                    <button
                      type="button"
                      className="st-btn st-btn-secondary"
                      onClick={() => setPromoStep(1)}
                    >
                      Back
                    </button>
                    <button
                      type="button"
                      className="st-btn st-btn-primary"
                      onClick={() => setPromoStep(3)}
                    >
                      Proceed to Confirm
                    </button>
                  </div>
                </div>
              )}

              {promoStep === 3 && (
                <div className="st-page-stack" style={{ gap: 12 }}>
                  <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.9rem" }}>
                    <input
                      type="checkbox"
                      checked={promoConfirmed}
                      onChange={(e) => setPromoConfirmed(e.target.checked)}
                    />
                    I understand the current term will become read-only after promotion.
                  </label>
                  <div className="st-chip-row">
                    <button
                      type="button"
                      className="st-btn st-btn-secondary"
                      onClick={() => setPromoStep(2)}
                    >
                      Back
                    </button>
                    <button
                      type="button"
                      className="st-btn st-btn-warn"
                      disabled={!promoConfirmed}
                      onClick={() => {
                        setNotice(
                          "Dry-run preview confirmed. Connect backend promotion API to execute."
                        );
                        setPromoStep(1);
                        setPromoConfirmed(false);
                      }}
                    >
                      Run Promotion (Preview Only)
                    </button>
                  </div>
                </div>
              )}
            </section>

            <section className="st-card">
              <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                Past Archives
              </h3>
              <div className="st-table-wrap">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>Term</th>
                      <th>Labs</th>
                      <th>Students</th>
                      <th>Archived Date</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {STUB_ARCHIVES.map((a) => (
                      <tr key={a.id}>
                        <td><strong>{a.term}</strong></td>
                        <td>{a.labsCount}</td>
                        <td>{a.studentsCount}</td>
                        <td className="muted-sm">{a.archivedAt}</td>
                        <td><span className="st-pill st-pill-muted">{a.status}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {/* 6. System Health & Queue Monitor */}
        {activeNav === "health" && (
          <>
            {/* TODO: connect to backend system health & queue monitor endpoints when added to api.js */}
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">System Health &amp; Queue Monitor</h2>
                <p className="st-page-sub">
                  Container runner status, execution queue metrics, and failed job telemetry.
                </p>
              </div>
              <span className="st-pill st-pill-gold">Metrics Preview</span>
            </div>

            <div className="st-kpi-grid">
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Active Workers</div>
                  <div className="st-kpi-value">6 max</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">memory</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Queue Depth</div>
                  <div className="st-kpi-value">0</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">queue</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Avg Run Latency</div>
                  <div className="st-kpi-value">—</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">speed</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Sandbox Isolation</div>
                  <div className="st-kpi-value" style={{ fontSize: "1.1rem" }}>Docker</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">verified_user</span>
                </span>
              </div>
            </div>

            <div className="st-labs-grid">
              {STUB_CONTAINERS.map((c) => (
                <div key={c.name} className="st-lab-card">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <strong style={{ color: "var(--primary)" }}>{c.name}</strong>
                    <span className={`status-badge ${c.status === "Healthy" ? "status-approved" : "status-not_started"}`}>
                      {c.status}
                    </span>
                  </div>
                  <div className="muted-sm" style={{ fontFamily: "var(--font-mono)" }}>
                    {c.image}
                  </div>
                  <div className="muted-sm">{c.limits}</div>
                  <div className="muted-sm">Network: {c.network}</div>
                </div>
              ))}
            </div>

            <section className="st-card">
              <h3 className="st-card-title" style={{ marginBottom: 10 }}>
                Recent Failed Jobs
              </h3>
              {STUB_FAILED_JOBS.length === 0 ? (
                <p className="muted-sm" style={{ margin: 0 }}>
                  No failed execution jobs reported. Connect the backend queue telemetry
                  endpoint to stream live job errors.
                </p>
              ) : null}
            </section>
          </>
        )}

        {/* 7. Backups & Audit Log */}
        {activeNav === "activity" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Backups &amp; Audit Log</h2>
                <p className="st-page-sub">
                  Inspect platform activity logs and manage SQLite backup snapshots.
                </p>
              </div>
            </div>

            <div className="st-subtab-row" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={auditTab === "audit"}
                className={`st-subtab ${auditTab === "audit" ? "st-subtab-active" : ""}`}
                onClick={() => setAuditTab("audit")}
              >
                Audit Log ({activity.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={auditTab === "backups"}
                className={`st-subtab ${auditTab === "backups" ? "st-subtab-active" : ""}`}
                onClick={() => setAuditTab("backups")}
              >
                Database Backups
              </button>
            </div>

            {auditTab === "audit" && (
              <section className="st-card">
                <div className="st-card-head">
                  <div className="st-chip-row">
                    <input
                      type="search"
                      className="st-input-light"
                      style={{ width: 240 }}
                      placeholder="Search actor, title, detail..."
                      value={activitySearch}
                      onChange={(e) => setActivitySearch(e.target.value)}
                    />
                    <select
                      className="st-select-light"
                      style={{ width: 170 }}
                      value={activitySourceFilter}
                      onChange={(e) => setActivitySourceFilter(e.target.value)}
                    >
                      <option value="ALL">All sources</option>
                      {activitySources.map((src) => (
                        <option key={src} value={src}>
                          {src}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="st-table-wrap">
                  <table className="st-table">
                    <thead>
                      <tr>
                        <th>Source</th>
                        <th>Event</th>
                        <th>Actor</th>
                        <th>Timestamp</th>
                        <th style={{ textAlign: "right" }}>Metadata</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredActivity.map((item, idx) => (
                        <tr key={idx}>
                          <td>
                            <span className="st-pill st-pill-muted">{item.source}</span>
                          </td>
                          <td>
                            <strong>{item.title}</strong>
                            {expandedActivityIdx === idx && (
                              <div className="muted-sm" style={{ marginTop: 4 }}>
                                {item.detail}
                              </div>
                            )}
                          </td>
                          <td>{item.actor}</td>
                          <td className="muted-sm">{formatDate(item.created_at)}</td>
                          <td style={{ textAlign: "right" }}>
                            <button
                              type="button"
                              className="st-btn st-btn-secondary st-btn-sm"
                              onClick={() =>
                                setExpandedActivityIdx(
                                  expandedActivityIdx === idx ? null : idx
                                )
                              }
                            >
                              {expandedActivityIdx === idx ? "Hide" : "Details"}
                            </button>
                          </td>
                        </tr>
                      ))}
                      {filteredActivity.length === 0 && (
                        <tr>
                          <td colSpan={5} className="muted-sm">
                            No activity entries match your filter.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            )}

            {auditTab === "backups" && (
              <section className="st-card">
                {/* TODO: connect to backend backup/restore endpoints when added to api.js */}
                <div className="st-card-head">
                  <div>
                    <h3 className="st-card-title">Database Backups</h3>
                    <p className="st-card-sub">
                      Server-side SQLite backups are managed via <code>backend/backup.py</code>.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="st-btn st-btn-primary st-btn-sm"
                    onClick={handleTriggerStubBackup}
                  >
                    <span className="material-symbols-outlined">backup</span>
                    Create Backup
                  </button>
                </div>

                <div className="st-table-wrap">
                  <table className="st-table">
                    <thead>
                      <tr>
                        <th>Filename</th>
                        <th>Size</th>
                        <th>Created</th>
                        <th>Status</th>
                        <th style={{ textAlign: "right" }}>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {stubBackups.map((bk) => (
                        <tr key={bk.id}>
                          <td style={{ fontFamily: "var(--font-mono)" }}>{bk.filename}</td>
                          <td className="muted-sm">{bk.size}</td>
                          <td className="muted-sm">{bk.createdAt}</td>
                          <td>
                            <span className="st-pill st-pill-muted">{bk.status}</span>
                          </td>
                          <td style={{ textAlign: "right" }}>
                            <button
                              type="button"
                              className="st-btn st-btn-secondary st-btn-sm"
                              onClick={() => setRestoreTarget(bk)}
                            >
                              Restore
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}

            {restoreTarget && (
              <div className="st-modal-backdrop" role="dialog" aria-modal="true">
                <div className="st-modal">
                  <h3 className="st-card-title">Confirm Database Restore</h3>
                  <p className="st-card-sub" style={{ marginTop: 8 }}>
                    You selected <strong>{restoreTarget.filename}</strong>. Live restore is
                    disabled in the UI until the backend restore endpoint is connected. Use
                    the README restore steps with <code>backend/backup.py</code> on the server.
                  </p>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "flex-end",
                      gap: 8,
                      marginTop: 18,
                    }}
                  >
                    <button
                      type="button"
                      className="st-btn st-btn-secondary st-btn-sm"
                      onClick={() => setRestoreTarget(null)}
                    >
                      Close
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>
        )}

        {/* 8. Auth Codes */}
        {activeNav === "codes" && (
          <section className="st-card" style={{ maxWidth: 500 }}>
            <h2 className="st-page-title" style={{ marginBottom: 6 }}>
              Issue One-Time Code
            </h2>
            <p className="st-page-sub" style={{ marginBottom: 16 }}>
              Generate an activation or password-reset code for a student or faculty account.
            </p>
            <form onSubmit={handleIssueCode} className="st-page-stack" style={{ gap: 12 }}>
              <div className="st-field">
                <label className="st-field-label" htmlFor="cd-reg">
                  Reg No / Faculty ID
                </label>
                <input
                  id="cd-reg"
                  className="st-input-light"
                  value={codeRegNo}
                  onChange={(e) => setCodeRegNo(e.target.value)}
                  required
                />
              </div>
              <div className="st-field">
                <label className="st-field-label" htmlFor="cd-purp">
                  Purpose
                </label>
                <select
                  id="cd-purp"
                  className="st-select-light"
                  value={codePurpose}
                  onChange={(e) => setCodePurpose(e.target.value)}
                >
                  <option value="activation">Activation</option>
                  <option value="password_reset">Password Reset</option>
                </select>
              </div>
              <button type="submit" className="st-btn st-btn-primary">
                Generate Code
              </button>
            </form>
            {issuedCodeInfo && (
              <div className="st-alert st-alert-success" style={{ marginTop: 14, marginBottom: 0 }}>
                Code for {issuedCodeInfo.reg_no}: <strong>{issuedCodeInfo.code}</strong>
              </div>
            )}
          </section>
        )}

        {/* 9. Profile & Password */}
        {activeNav === "account" && <ProfilePasswordView user={user} />}
      </div>
    </DashboardLayout>
  );
}
