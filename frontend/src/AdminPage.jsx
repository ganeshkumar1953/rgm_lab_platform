import { useCallback, useEffect, useState } from "react";
import {
  TOKEN_KEY,
  changePassword,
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

const NAV_ITEMS = [
  { key: "progress", label: "Progress" },
  { key: "users", label: "Users" },
  { key: "labs", label: "Labs & Sections" },
  { key: "imports", label: "Imports" },
  { key: "schedule", label: "Schedule" },
  { key: "codes", label: "Auth Codes" },
  { key: "activity", label: "Activity Log" },
  { key: "account", label: "Account" },
];

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function formatDate(isoString) {
  if (!isoString) return "";
  const normalized = isoString.endsWith("Z") ? isoString : `${isoString}Z`;
  return new Date(normalized).toLocaleString();
}

export default function AdminPage({ user, onLogout }) {
  const [activeNav, setActiveNav] = useState("progress");
  const [progress, setProgress] = useState([]);
  const [users, setUsers] = useState([]);
  const [roleFilter, setRoleFilter] = useState("");
  const [labs, setLabs] = useState([]);
  const [batches, setBatches] = useState([]);
  const [assignments, setAssignments] = useState([]);
  const [timetable, setTimetable] = useState([]);
  const [holidays, setHolidays] = useState([]);
  const [substitutes, setSubstitutes] = useState([]);
  const [activity, setActivity] = useState([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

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

  const [rosterFile, setRosterFile] = useState(null);
  const [rosterBatchId, setRosterBatchId] = useState("");
  const [assignFile, setAssignFile] = useState(null);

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

  const [codeRegNo, setCodeRegNo] = useState("");
  const [codePurpose, setCodePurpose] = useState("activation");
  const [issuedCodeInfo, setIssuedCodeInfo] = useState(null);

  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");

  const loadAll = useCallback(async () => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    setError("");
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
      setError(err.message);
    }
  }, [roleFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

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

  async function handleRosterImport(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token || !rosterFile) return;
    setError("");
    setNotice("");
    try {
      const res = await importAdminRoster(token, rosterFile, rosterBatchId ? Number(rosterBatchId) : null);
      setRosterFile(null);
      setNotice(`Roster imported: ${res.imported_count} imported, ${res.skipped_count} skipped, ${res.failed_count} failed.`);
      await loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleAssignImport(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token || !assignFile) return;
    setError("");
    setNotice("");
    try {
      const res = await importAdminAssignmentsFile(token, assignFile);
      setAssignFile(null);
      setNotice(`Assignments imported: ${res.created} created, ${res.skipped} skipped, ${res.failed} failed.`);
      await loadAll();
    } catch (err) {
      setError(err.message);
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

  async function handlePasswordChange(e) {
    e.preventDefault();
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    if (newPw.length < 10 || newPw !== confirmPw) {
      setError("New password must be 10+ characters and match confirmation.");
      return;
    }
    setError("");
    setNotice("");
    try {
      await changePassword(token, currentPw, newPw);
      setCurrentPw("");
      setNewPw("");
      setConfirmPw("");
      setNotice("Password updated.");
    } catch (err) {
      setError(err.message);
    }
  }

  const facultyList = users.filter((u) => u.role === "faculty");
  const initials = (user.name || "A").slice(0, 2).toUpperCase();

  return (
    <div className="lab-page">
      <header className="lab-header">
        <div className="lab-brand">
          <span className="lab-title">College Lab Platform · Admin</span>
        </div>
        <div className="header-right">
          <button
            type="button"
            className="profile-chip"
            onClick={() => setActiveNav("account")}
          >
            <span className="profile-avatar" aria-hidden="true">{initials}</span>
            <span className="lab-user">
              {user.name} <span className="role-badge">{user.role}</span>
            </span>
          </button>
          <button type="button" className="header-logout-btn" onClick={onLogout}>
            Logout
          </button>
        </div>
      </header>

      <div className="student-shell">
        <aside className="sidebar" aria-label="Admin navigation">
          <nav className="sidebar-nav">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.key}
                type="button"
                className={`sidebar-item ${activeNav === item.key ? "sidebar-item-active" : ""}`}
                onClick={() => {
                  setActiveNav(item.key);
                  setError("");
                  setNotice("");
                }}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </aside>

        <main className="student-main">
          {error && <div className="error">{error}</div>}
          {notice && <div className="success-msg">{notice}</div>}

          {activeNav === "progress" && (
            <>
              <h2 className="section-title">Lab & Section Progress</h2>
              <div className="item-list">
                {progress.map((row) => (
                  <div key={`${row.lab_id}:${row.batch_id}`} className="item-card">
                    <div className="item-card-top">
                      <div>
                        <span className="exp-number">{row.lab_code} · {row.batch_name}</span>
                        <h3 className="item-title">{row.lab_name}</h3>
                        <span className="muted-sm">
                          Students: {row.student_count} · Experiments: {row.experiment_count} ·
                          Submitted: {row.submitted_count} · Approved: {row.approved_count} ·
                          Changes Requested: {row.changes_requested_count}
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
                {progress.length === 0 && <p className="muted-sm">No active lab sections yet.</p>}
              </div>
            </>
          )}

          {activeNav === "users" && (
            <div className="faculty-grid">
              <section className="panel-card">
                <h2 className="section-title">Add User</h2>
                <form onSubmit={handleCreateUser} className="dark-form">
                  <div className="field">
                    <label htmlFor="adm-reg">Reg No / Faculty ID</label>
                    <input id="adm-reg" className="dark-input" value={newUserReg} onChange={(e) => setNewUserReg(e.target.value)} required />
                  </div>
                  <div className="field">
                    <label htmlFor="adm-name">Full Name</label>
                    <input id="adm-name" className="dark-input" value={newUserName} onChange={(e) => setNewUserName(e.target.value)} required />
                  </div>
                  <div className="field">
                    <label htmlFor="adm-role">Role</label>
                    <select id="adm-role" className="dark-select" value={newUserRole} onChange={(e) => setNewUserRole(e.target.value)}>
                      <option value="student">Student</option>
                      <option value="faculty">Faculty</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="adm-email">Email (optional)</label>
                    <input id="adm-email" className="dark-input" value={newUserEmail} onChange={(e) => setNewUserEmail(e.target.value)} />
                  </div>
                  <div className="field">
                    <label htmlFor="adm-phone">Phone (optional)</label>
                    <input id="adm-phone" className="dark-input" value={newUserPhone} onChange={(e) => setNewUserPhone(e.target.value)} />
                  </div>
                  <button type="submit">Create User</button>
                </form>
              </section>

              <section>
                <div className="toolbar-row">
                  <h2 className="section-title" style={{ marginBottom: 0 }}>Users ({users.length})</h2>
                  <select className="dark-select" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
                    <option value="">All roles</option>
                    <option value="faculty">Faculty</option>
                    <option value="student">Student</option>
                    <option value="admin">Admin</option>
                  </select>
                </div>
                <div className="item-list">
                  {users.slice(0, 60).map((u) => (
                    <div key={u.id} className="item-card">
                      <span className="exp-number">{u.reg_no} · {u.role}</span>
                      <h3 className="item-title">{u.name}</h3>
                      <span className="muted-sm">{u.email || "No email"} {u.phone ? `· ${u.phone}` : ""}</span>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          )}

          {activeNav === "labs" && (
            <div className="faculty-grid">
              <section className="panel-card">
                <h2 className="section-title">Create Lab & Section</h2>
                <form onSubmit={handleCreateLab} className="dark-form" style={{ marginBottom: "1rem" }}>
                  <div className="field"><label htmlFor="lab-c">Lab Code</label><input id="lab-c" className="dark-input" value={labCode} onChange={(e) => setLabCode(e.target.value)} placeholder="e.g. ML" required /></div>
                  <div className="field"><label htmlFor="lab-n">Lab Name</label><input id="lab-n" className="dark-input" value={labName} onChange={(e) => setLabName(e.target.value)} placeholder="Machine Learning" required /></div>
                  <button type="submit">Create Lab</button>
                </form>
                <form onSubmit={handleCreateBatch} className="dark-form" style={{ marginBottom: "1rem" }}>
                  <div className="field"><label htmlFor="bat-n">Section / Batch Name</label><input id="bat-n" className="dark-input" value={batchName} onChange={(e) => setBatchName(e.target.value)} placeholder="e.g. CSE-A" required /></div>
                  <button type="submit">Create Section</button>
                </form>
                <form onSubmit={handleCreateAssignment} className="dark-form">
                  <div className="field">
                    <label htmlFor="asg-f">Faculty</label>
                    <select id="asg-f" className="dark-select" value={assignFacId} onChange={(e) => setAssignFacId(e.target.value)} required>
                      <option value="">Select faculty</option>
                      {facultyList.map((f) => <option key={f.id} value={f.id}>{f.name} ({f.reg_no})</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="asg-l">Lab</label>
                    <select id="asg-l" className="dark-select" value={assignLabId} onChange={(e) => setAssignLabId(e.target.value)} required>
                      <option value="">Select lab</option>
                      {labs.map((l) => <option key={l.id} value={l.id}>{l.code} — {l.name}</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="asg-b">Section</label>
                    <select id="asg-b" className="dark-select" value={assignBatchId} onChange={(e) => setAssignBatchId(e.target.value)} required>
                      <option value="">Select section</option>
                      {batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                    </select>
                  </div>
                  <button type="submit">Assign Faculty</button>
                </form>
              </section>
              <section>
                <h2 className="section-title">Active Assignments ({assignments.length})</h2>
                <div className="item-list">
                  {assignments.map((a) => (
                    <div key={a.id} className="item-card">
                      <span className="exp-number">{a.lab_code} · {a.batch_name}</span>
                      <h3 className="item-title">{a.faculty_name} ({a.faculty_reg_no})</h3>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          )}

          {activeNav === "imports" && (
            <div className="faculty-grid">
              <section className="panel-card">
                <h2 className="section-title">Import Student Roster (CSV/XLSX)</h2>
                <form onSubmit={handleRosterImport} className="dark-form">
                  <div className="field">
                    <label htmlFor="ros-b">Default Section (optional)</label>
                    <select id="ros-b" className="dark-select" value={rosterBatchId} onChange={(e) => setRosterBatchId(e.target.value)}>
                      <option value="">Use batch column in file</option>
                      {batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="ros-f">Roster File</label>
                    <input id="ros-f" type="file" accept=".csv,.xlsx" className="dark-input" onChange={(e) => setRosterFile(e.target.files?.[0] || null)} required />
                  </div>
                  <button type="submit">Import Students</button>
                </form>
              </section>
              <section className="panel-card">
                <h2 className="section-title">Import Faculty Assignments (CSV/XLSX)</h2>
                <p className="muted-sm">Columns: faculty_email (or faculty_reg_no), lab_code, batch_name</p>
                <form onSubmit={handleAssignImport} className="dark-form">
                  <div className="field">
                    <label htmlFor="asg-file">Assignments File</label>
                    <input id="asg-file" type="file" accept=".csv,.xlsx" className="dark-input" onChange={(e) => setAssignFile(e.target.files?.[0] || null)} required />
                  </div>
                  <button type="submit">Import Assignments</button>
                </form>
              </section>
            </div>
          )}

          {activeNav === "schedule" && (
            <div className="faculty-grid">
              <section className="panel-card">
                <h2 className="section-title">Timetable, Holidays & Substitutes</h2>
                <form onSubmit={handleCreateTimetable} className="dark-form" style={{ marginBottom: "1rem" }}>
                  <div className="field"><label htmlFor="tt-l">Lab</label><select id="tt-l" className="dark-select" value={ttLabId} onChange={(e) => setTtLabId(e.target.value)} required><option value="">Select lab</option>{labs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}</select></div>
                  <div className="field"><label htmlFor="tt-b">Section</label><select id="tt-b" className="dark-select" value={ttBatchId} onChange={(e) => setTtBatchId(e.target.value)} required><option value="">Select section</option>{batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></div>
                  <div className="field"><label htmlFor="tt-d">Day</label><select id="tt-d" className="dark-select" value={ttDay} onChange={(e) => setTtDay(e.target.value)}>{DAYS.map((d, idx) => <option key={d} value={idx}>{d}</option>)}</select></div>
                  <div style={{ display: "flex", gap: "0.5rem" }}>
                    <div className="field" style={{ flex: 1 }}><label htmlFor="tt-s">Start</label><input id="tt-s" type="time" className="dark-input" value={ttStart} onChange={(e) => setTtStart(e.target.value)} required /></div>
                    <div className="field" style={{ flex: 1 }}><label htmlFor="tt-e">End</label><input id="tt-e" type="time" className="dark-input" value={ttEnd} onChange={(e) => setTtEnd(e.target.value)} required /></div>
                  </div>
                  <button type="submit">Add Timetable Slot</button>
                </form>

                <form onSubmit={handleCreateHoliday} className="dark-form" style={{ marginBottom: "1rem" }}>
                  <div className="field"><label htmlFor="hol-d">Holiday Date</label><input id="hol-d" type="date" className="dark-input" value={holDate} onChange={(e) => setHolDate(e.target.value)} required /></div>
                  <div className="field"><label htmlFor="hol-n">Holiday Name</label><input id="hol-n" className="dark-input" value={holName} onChange={(e) => setHolName(e.target.value)} required /></div>
                  <button type="submit">Add Holiday</button>
                </form>

                <form onSubmit={handleCreateSubstitute} className="dark-form">
                  <div className="field"><label htmlFor="sub-l">Substitute Lab</label><select id="sub-l" className="dark-select" value={subLabId} onChange={(e) => setSubLabId(e.target.value)} required><option value="">Select lab</option>{labs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}</select></div>
                  <div className="field"><label htmlFor="sub-b">Substitute Section</label><select id="sub-b" className="dark-select" value={subBatchId} onChange={(e) => setSubBatchId(e.target.value)} required><option value="">Select section</option>{batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></div>
                  <div className="field"><label htmlFor="sub-f">Substitute Faculty</label><select id="sub-f" className="dark-select" value={subFacId} onChange={(e) => setSubFacId(e.target.value)} required><option value="">Select faculty</option>{facultyList.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></div>
                  <div className="field"><label htmlFor="sub-d">Date</label><input id="sub-d" type="date" className="dark-input" value={subDate} onChange={(e) => setSubDate(e.target.value)} required /></div>
                  <div style={{ display: "flex", gap: "0.5rem" }}>
                    <div className="field" style={{ flex: 1 }}><label htmlFor="sub-s">Start</label><input id="sub-s" type="time" className="dark-input" value={subStart} onChange={(e) => setSubStart(e.target.value)} required /></div>
                    <div className="field" style={{ flex: 1 }}><label htmlFor="sub-e">End</label><input id="sub-e" type="time" className="dark-input" value={subEnd} onChange={(e) => setSubEnd(e.target.value)} required /></div>
                  </div>
                  <div className="field"><label htmlFor="sub-n">Note</label><input id="sub-n" className="dark-input" value={subNote} onChange={(e) => setSubNote(e.target.value)} /></div>
                  <button type="submit">Assign Substitute</button>
                </form>
              </section>

              <section>
                <h2 className="section-title">Configured Schedule</h2>
                <div className="item-list">
                  {timetable.map((s) => (
                    <div key={s.id} className="item-card">
                      <div className="item-card-top">
                        <span className="muted-sm">{DAYS[s.day_of_week]} {s.start_time}–{s.end_time} (Lab #{s.lab_id}, Batch #{s.batch_id})</span>
                        <button type="button" className="secondary-sm-btn" onClick={() => deleteAdminTimetableSlot(localStorage.getItem(TOKEN_KEY), s.id).then(loadAll)}>Delete</button>
                      </div>
                    </div>
                  ))}
                  {holidays.map((h) => (
                    <div key={h.id} className="item-card">
                      <div className="item-card-top">
                        <span className="muted-sm">Holiday: {h.holiday_date} — {h.name}</span>
                        <button type="button" className="secondary-sm-btn" onClick={() => deleteAdminHoliday(localStorage.getItem(TOKEN_KEY), h.id).then(loadAll)}>Delete</button>
                      </div>
                    </div>
                  ))}
                  {substitutes.map((sub) => (
                    <div key={sub.id} className="item-card">
                      <div className="item-card-top">
                        <span className="muted-sm">Substitute: {sub.override_date} ({sub.start_time}–{sub.end_time}) · Faculty #{sub.substitute_faculty_id}</span>
                        <button type="button" className="secondary-sm-btn" onClick={() => deleteAdminSubstitute(localStorage.getItem(TOKEN_KEY), sub.id).then(loadAll)}>Delete</button>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          )}

          {activeNav === "codes" && (
            <section className="panel-card" style={{ maxWidth: 480 }}>
              <h2 className="section-title">Issue One-Time Code</h2>
              <form onSubmit={handleIssueCode} className="dark-form">
                <div className="field"><label htmlFor="cd-reg">Reg No / Faculty ID</label><input id="cd-reg" className="dark-input" value={codeRegNo} onChange={(e) => setCodeRegNo(e.target.value)} required /></div>
                <div className="field">
                  <label htmlFor="cd-purp">Purpose</label>
                  <select id="cd-purp" className="dark-select" value={codePurpose} onChange={(e) => setCodePurpose(e.target.value)}>
                    <option value="activation">Activation</option>
                    <option value="password_reset">Password Reset</option>
                  </select>
                </div>
                <button type="submit">Generate Code</button>
              </form>
              {issuedCodeInfo && (
                <div className="auth-success" style={{ marginTop: "1rem" }}>
                  Code for {issuedCodeInfo.reg_no}: <strong>{issuedCodeInfo.code}</strong>
                </div>
              )}
            </section>
          )}

          {activeNav === "activity" && (
            <section>
              <h2 className="section-title">Unified Activity Log</h2>
              <div className="item-list">
                {activity.map((item, idx) => (
                  <div key={idx} className="item-card">
                    <span className="exp-number">{item.source} · {item.title}</span>
                    <div className="item-title" style={{ fontSize: "0.95rem" }}>{item.actor}</div>
                    <span className="muted-sm">{item.detail} · {formatDate(item.created_at)}</span>
                  </div>
                ))}
              </div>
            </section>
          )}

          {activeNav === "account" && (
            <section className="item-card" style={{ maxWidth: 480 }}>
              <h2 className="section-title">Admin Account</h2>
              <div className="info-row"><span className="info-label">Name</span><span className="info-value">{user.name}</span></div>
              <div className="info-row"><span className="info-label">ID</span><span className="info-value">{user.reg_no}</span></div>
              <form onSubmit={handlePasswordChange} className="dark-form" style={{ marginTop: "1rem" }}>
                <div className="field"><label htmlFor="adm-cur">Current Password</label><input id="adm-cur" type="password" value={currentPw} onChange={(e) => setCurrentPw(e.target.value)} required /></div>
                <div className="field"><label htmlFor="adm-npw">New Password</label><input id="adm-npw" type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} required /></div>
                <div className="field"><label htmlFor="adm-cpw">Confirm Password</label><input id="adm-cpw" type="password" value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} required /></div>
                <button type="submit">Update Password</button>
              </form>
            </section>
          )}
        </main>
      </div>
    </div>
  );
}
