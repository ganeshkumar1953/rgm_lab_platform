import { useState } from "react";
import DashboardLayout, { ROLE_NAV_ITEMS } from "./components/DashboardLayout.jsx";
import ProfilePasswordView from "./components/ProfilePasswordView.jsx";

// TODO: connect to FastAPI HOD endpoints when available (overview, pending approvals, at-risk students, semester report)
const FALLBACK_SECTIONS = [];
const FALLBACK_LABS = [];
const FALLBACK_FACULTY = [];
const FALLBACK_PENDING = [];
const FALLBACK_AT_RISK = [];

function escapeCsvCell(value) {
  const str = String(value ?? "");
  if (str.includes(",") || str.includes('"') || str.includes("\n")) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

/**
 * Strictly view-only Head of Department (HOD) portal.
 * Uses RGMCET Cream & Gold tokens and typed fallback states until HOD backend APIs exist.
 */
export default function HodPage({ user, onLogout }) {
  const [activeNav, setActiveNav] = useState("overview");
  const [pendingFacultyFilter, setPendingFacultyFilter] = useState("ALL");
  const [pendingLabFilter, setPendingLabFilter] = useState("ALL");
  const [riskSectionFilter, setRiskSectionFilter] = useState("ALL");
  const [exportNotice, setExportNotice] = useState("");

  const facultyOptions = Array.from(
    new Set(FALLBACK_PENDING.map((p) => p.faculty))
  ).sort();
  const labOptions = Array.from(
    new Set(FALLBACK_PENDING.map((p) => p.lab))
  ).sort();
  const sectionOptions = Array.from(
    new Set(FALLBACK_AT_RISK.map((s) => s.section))
  ).sort();

  const filteredPending = FALLBACK_PENDING.filter((row) => {
    if (pendingFacultyFilter !== "ALL" && row.faculty !== pendingFacultyFilter) {
      return false;
    }
    if (pendingLabFilter !== "ALL" && row.lab !== pendingLabFilter) {
      return false;
    }
    return true;
  });

  const filteredAtRisk = FALLBACK_AT_RISK.filter((row) => {
    if (riskSectionFilter !== "ALL" && row.section !== riskSectionFilter) {
      return false;
    }
    return true;
  });

  function handleExportReportCsv() {
    const header = ["Lab", "Section", "Faculty", "Students", "Completion %", "Pending"];
    const rows = FALLBACK_SECTIONS.map((sec) =>
      [sec.lab, sec.section, sec.faculty, sec.students, sec.completionPct, sec.pending]
        .map(escapeCsvCell)
        .join(",")
    );
    const csv = [header.join(","), ...rows].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "cse_hod_semester_report.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setExportNotice("Semester report CSV downloaded.");
  }

  return (
    <DashboardLayout
      pageTitle="HOD Portal"
      user={user}
      role="hod"
      navItems={ROLE_NAV_ITEMS.hod}
      activeNav={activeNav}
      onSelectNav={(key) => {
        setActiveNav(key);
        setExportNotice("");
      }}
      onLogout={onLogout}
      headerRight={
        <span className="st-pill st-pill-muted">
          <span className="material-symbols-outlined">visibility</span>
          View-Only
        </span>
      }
    >
      <div className="st-page-stack">
        {exportNotice && (
          <div className="st-alert st-alert-success" role="status">
            {exportNotice}
          </div>
        )}

        {activeNav !== "account" && (
          <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
            <strong>View-Only Department Portal:</strong> Connect FastAPI HOD analytics
            endpoints in <code>api.js</code> to populate live department metrics.
          </div>
        )}

        {/* 1. Department Overview */}
        {activeNav === "overview" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Department Overview</h2>
                <p className="st-page-sub">
                  Department of Computer Science &amp; Engineering · Read-only executive summary
                </p>
              </div>
            </div>

            <div className="st-kpi-grid">
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Active Labs</div>
                  <div className="st-kpi-value">{FALLBACK_LABS.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">science</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Faculty Assigned</div>
                  <div className="st-kpi-value">{FALLBACK_FACULTY.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">co_present</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">Pending Approvals</div>
                  <div className="st-kpi-value">{FALLBACK_PENDING.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">pending_actions</span>
                </span>
              </div>
              <div className="st-kpi-card">
                <div>
                  <div className="st-kpi-label">At-Risk Students</div>
                  <div className="st-kpi-value">{FALLBACK_AT_RISK.length}</div>
                </div>
                <span className="st-kpi-icon">
                  <span className="material-symbols-outlined">warning</span>
                </span>
              </div>
            </div>

            <div className="st-compare-grid">
              <section className="st-card">
                <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                  Completion by Year &amp; Section
                </h3>
                {FALLBACK_SECTIONS.length === 0 ? (
                  <p className="muted-sm" style={{ margin: 0 }}>
                    No section completion metrics loaded yet.
                  </p>
                ) : (
                  <div className="st-bar-list">
                    {FALLBACK_SECTIONS.map((sec) => (
                      <div key={`${sec.lab}-${sec.section}`} className="st-bar-row">
                        <div className="st-bar-head">
                          <span>
                            {sec.section} · {sec.lab}
                          </span>
                          <strong>{sec.completionPct}%</strong>
                        </div>
                        <div className="st-progress-track">
                          <div
                            className="st-progress-fill"
                            style={{ width: `${sec.completionPct}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="st-card">
                <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                  Lab-Wise Progress
                </h3>
                {FALLBACK_LABS.length === 0 ? (
                  <p className="muted-sm" style={{ margin: 0 }}>
                    No lab-wise metrics loaded yet.
                  </p>
                ) : (
                  <div className="st-bar-list">
                    {FALLBACK_LABS.map((lab) => (
                      <div key={lab.code} className="st-bar-row">
                        <div className="st-bar-head">
                          <span>
                            {lab.code} · {lab.name}
                          </span>
                          <strong>{lab.completionPct}%</strong>
                        </div>
                        <div className="st-progress-track">
                          <div
                            className="st-progress-fill"
                            style={{ width: `${lab.completionPct}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>

            <section className="st-card">
              <h3 className="st-card-title" style={{ marginBottom: 12 }}>
                Faculty Summary
              </h3>
              <div className="st-table-wrap">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>Faculty</th>
                      <th>Assigned Labs</th>
                      <th>Sections</th>
                      <th>Pending Reviews</th>
                      <th>Completion %</th>
                    </tr>
                  </thead>
                  <tbody>
                    {FALLBACK_FACULTY.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="muted-sm">
                          No faculty summary records available yet.
                        </td>
                      </tr>
                    ) : (
                      FALLBACK_FACULTY.map((f) => (
                        <tr key={f.id}>
                          <td><strong>{f.name}</strong></td>
                          <td>{f.labs}</td>
                          <td>{f.sections}</td>
                          <td>{f.pending}</td>
                          <td>{f.completionPct}%</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {/* 2. Pending Approvals Tracker */}
        {activeNav === "approvals" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Pending Approvals Tracker</h2>
                <p className="st-page-sub">
                  Overdue and ungraded submissions across department labs (view-only).
                </p>
              </div>
              <div className="st-chip-row">
                <select
                  className="st-select-light"
                  style={{ width: 180 }}
                  value={pendingFacultyFilter}
                  onChange={(e) => setPendingFacultyFilter(e.target.value)}
                >
                  <option value="ALL">All Faculty</option>
                  {facultyOptions.map((f) => (
                    <option key={f} value={f}>{f}</option>
                  ))}
                </select>
                <select
                  className="st-select-light"
                  style={{ width: 170 }}
                  value={pendingLabFilter}
                  onChange={(e) => setPendingLabFilter(e.target.value)}
                >
                  <option value="ALL">All Labs</option>
                  {labOptions.map((l) => (
                    <option key={l} value={l}>{l}</option>
                  ))}
                </select>
              </div>
            </div>

            <section className="st-card">
              <div className="st-table-wrap">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>Lab</th>
                      <th>Section</th>
                      <th>Faculty</th>
                      <th>Experiment</th>
                      <th>Pending Count</th>
                      <th>Oldest Submitted</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredPending.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="muted-sm">
                          No pending approval alerts loaded.
                        </td>
                      </tr>
                    ) : (
                      filteredPending.map((row) => (
                        <tr key={row.id}>
                          <td><strong>{row.lab}</strong></td>
                          <td>{row.section}</td>
                          <td>{row.faculty}</td>
                          <td>{row.experiment}</td>
                          <td>{row.pendingCount}</td>
                          <td className="muted-sm">{row.oldestDate}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {/* 3. Students Falling Behind */}
        {activeNav === "at_risk" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Students Falling Behind</h2>
                <p className="st-page-sub">
                  Students below completion threshold with missing or unapproved experiments.
                </p>
              </div>
              <select
                className="st-select-light"
                style={{ width: 180 }}
                value={riskSectionFilter}
                onChange={(e) => setRiskSectionFilter(e.target.value)}
              >
                <option value="ALL">All Sections</option>
                {sectionOptions.map((sec) => (
                  <option key={sec} value={sec}>{sec}</option>
                ))}
              </select>
            </div>

            <section className="st-card">
              <div className="st-table-wrap">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>Roll No.</th>
                      <th>Student Name</th>
                      <th>Section</th>
                      <th>Completion %</th>
                      <th>Missing Experiments</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredAtRisk.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="muted-sm">
                          No at-risk student records loaded yet.
                        </td>
                      </tr>
                    ) : (
                      filteredAtRisk.map((stu) => (
                        <tr key={stu.regNo}>
                          <td style={{ fontFamily: "var(--font-mono)" }}>{stu.regNo}</td>
                          <td>{stu.name}</td>
                          <td>{stu.section}</td>
                          <td>{stu.completionPct}%</td>
                          <td>{stu.missingCount}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {/* 4. Semester Report */}
        {activeNav === "reports" && (
          <>
            <div className="st-page-header">
              <div>
                <h2 className="st-page-title">Semester Report</h2>
                <p className="st-page-sub">
                  Consolidated department lab performance summary for print or CSV export.
                </p>
              </div>
              <div className="st-chip-row">
                <button
                  type="button"
                  className="st-btn st-btn-secondary"
                  onClick={() => window.print()}
                >
                  <span className="material-symbols-outlined">print</span>
                  Print Report
                </button>
                <button
                  type="button"
                  className="st-btn st-btn-primary"
                  onClick={handleExportReportCsv}
                >
                  <span className="material-symbols-outlined">download</span>
                  Export CSV
                </button>
              </div>
            </div>

            <section className="st-card">
              <div className="st-table-wrap">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>Lab</th>
                      <th>Section</th>
                      <th>Faculty</th>
                      <th>Students</th>
                      <th>Completion %</th>
                      <th>Pending</th>
                    </tr>
                  </thead>
                  <tbody>
                    {FALLBACK_SECTIONS.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="muted-sm">
                          No semester report rows available yet.
                        </td>
                      </tr>
                    ) : (
                      FALLBACK_SECTIONS.map((sec) => (
                        <tr key={`${sec.lab}-${sec.section}`}>
                          <td><strong>{sec.lab}</strong></td>
                          <td>{sec.section}</td>
                          <td>{sec.faculty}</td>
                          <td>{sec.students}</td>
                          <td>{sec.completionPct}%</td>
                          <td>{sec.pending}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {/* 5. Profile & Password */}
        {activeNav === "account" && <ProfilePasswordView user={user} />}
      </div>
    </DashboardLayout>
  );
}
