import { useEffect, useState } from "react";
import { BrandLogo } from "../PortalShell.jsx";

const COLLAPSE_KEY = "rgm_vpl_sidebar_collapsed";

/** Default role-adapted navigation links matching the Stitch Sidebar Layout screens. */
export const ROLE_NAV_ITEMS = {
  student: [
    { key: "home", label: "Dashboard" },
    { key: "labs", label: "My Labs" },
    { key: "submissions", label: "Submissions" },
    { key: "record", label: "Lab Record" },
    { key: "archive", label: "Past Semesters" },
    { key: "account", label: "Profile & Password" },
  ],
  faculty: [
    { key: "home", label: "Dashboard" },
    { key: "labs", label: "Labs & Experiments" },
    { key: "live", label: "Live Lab View" },
    { key: "approvals", label: "Review & Grading" },
    { key: "similarity", label: "Similarity Check" },
    { key: "students", label: "Marks & Export" },
    { key: "account", label: "Profile & Password" },
  ],
  hod: [
    { key: "overview", label: "Department Overview" },
    { key: "approvals", label: "Pending Approvals" },
    { key: "at_risk", label: "Students Falling Behind" },
    { key: "reports", label: "Semester Report" },
    { key: "account", label: "Profile & Password" },
  ],
  admin: [
    { key: "labs", label: "Academic Structure" },
    { key: "users", label: "User Management" },
    { key: "imports", label: "Bulk Import" },
    { key: "schedule", label: "Schedule & Holidays" },
    { key: "promotion", label: "Semester Promotion" },
    { key: "health", label: "System Health & Queue" },
    { key: "activity", label: "Backups & Audit Log" },
    { key: "codes", label: "Auth Codes" },
    { key: "account", label: "Profile & Password" },
  ],
};

const ROLE_LABELS = {
  student: "Student Portal",
  faculty: "Faculty Portal",
  hod: "HOD Portal",
  admin: "Admin Portal",
};

const ICON_PATHS = {
  home: "M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  overview: "M4 20V10M10 20V4M16 20v-8M22 20H2",
  labs: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3",
  live: "M12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0M4.9 4.9a10 10 0 0 0 0 14.2M19.1 4.9a10 10 0 0 1 0 14.2",
  submissions: "M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM9 8h6M9 12h6M9 16h4",
  record: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M9 13h6M9 17h4",
  archive: "M3 6h18v4H3zM5 10v9a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-9M10 14h4",
  approvals: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM8 12l3 3 5-6",
  similarity: "M8 8h12v12H8zM4 4h12v4M4 4v12h4",
  students: "M16 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM2 20a6 6 0 0 1 12 0M12 20a6 6 0 0 1 10 0",
  users: "M16 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM2 20a6 6 0 0 1 12 0M12 20a6 6 0 0 1 10 0",
  at_risk: "M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  reports: "M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM9 17v-5M12 17v-8M15 17v-3",
  imports: "M12 3v12M7 10l5 5 5-5M4 21h16",
  schedule: "M7 3v4M17 3v4M4 9h16M5 5h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z",
  promotion: "M12 19V5M5 12l7-7 7 7",
  health: "M3 12h4l3-8 4 16 3-8h4",
  activity: "M12 8v4l3 3M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
  codes: "M15 7a4 4 0 1 1-3.9 5H3v-2h8.1A4 4 0 0 1 15 7zM6 14v3M9 14v2",
  account: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
};

function SidebarIcon({ name }) {
  const d = ICON_PATHS[name] || "M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0";
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.85"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}

/**
 * Reusable RGMCET Virtual Programming Lab layout with a 240px collapsible left sidebar
 * that adapts navigation links by role (student, faculty, hod, admin).
 */
export default function DashboardLayout({
  user,
  role = user?.role || "student",
  navItems,
  activeNav,
  onSelectNav,
  onLogout,
  pageTitle,
  headerRight,
  children,
}) {
  const [collapsed, setCollapsed] = useState(
    () => localStorage.getItem(COLLAPSE_KEY) === "1"
  );
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
  }, [collapsed]);

  const roleKey = (role || "student").toLowerCase();
  const items = navItems || ROLE_NAV_ITEMS[roleKey] || ROLE_NAV_ITEMS.student;
  const portalLabel = ROLE_LABELS[roleKey] || "Lab Portal";
  const activeItem = items.find((item) => item.key === activeNav);
  const resolvedTitle = pageTitle || activeItem?.label || portalLabel;

  const initials = (user?.name || user?.reg_no || "U")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");

  function handleSelect(key) {
    setMobileOpen(false);
    if (onSelectNav) onSelectNav(key);
  }

  return (
    <div
      className={`dl-shell ${collapsed ? "dl-shell-collapsed" : ""} ${
        mobileOpen ? "dl-shell-mobile-open" : ""
      }`}
    >
      <div
        className="dl-backdrop"
        onClick={() => setMobileOpen(false)}
        aria-hidden="true"
      />

      <aside className="dl-sidebar" aria-label={`${portalLabel} navigation`}>
        <div className="dl-brand-row">
          <BrandLogo compact={collapsed} />
          <button
            type="button"
            className="dl-collapse-btn"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? "›" : "‹"}
          </button>
        </div>

        {!collapsed && (
          <div className="dl-role-heading">
            <div className="dl-app-name">RGMCET Virtual Lab</div>
            <span className="dl-role-tag">{portalLabel}</span>
          </div>
        )}

        <nav className="dl-nav">
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`dl-nav-item ${
                activeNav === item.key ? "dl-nav-item-active" : ""
              }`}
              onClick={() => handleSelect(item.key)}
              title={item.label}
            >
              <SidebarIcon name={item.key} />
              {!collapsed && <span>{item.label}</span>}
            </button>
          ))}
        </nav>

        <div className="dl-sidebar-footer">
          {!collapsed && user && (
            <div className="dl-user-card">
              <span className="dl-avatar" aria-hidden="true">
                {initials}
              </span>
              <div className="dl-user-meta">
                <div className="dl-user-name">{user.name}</div>
                <div className="dl-user-id">{user.reg_no}</div>
              </div>
            </div>
          )}
          <button
            type="button"
            className="dl-logout-btn"
            onClick={onLogout}
            title="Logout"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
            </svg>
            {!collapsed && <span>Logout</span>}
          </button>
        </div>
      </aside>

      <div className="dl-body">
        <header className="dl-topbar">
          <div className="dl-topbar-left">
            <button
              type="button"
              className="dl-mobile-menu-btn"
              onClick={() => setMobileOpen((o) => !o)}
              aria-label="Toggle navigation menu"
            >
              ☰
            </button>
            <h1 className="dl-page-title">{resolvedTitle}</h1>
          </div>

          <div className="dl-topbar-right">
            {headerRight}
            {user && (
              <button
                type="button"
                className="dl-profile-pill"
                onClick={() => handleSelect("account")}
                title="Profile & Password"
              >
                <span className="dl-avatar" aria-hidden="true">
                  {initials}
                </span>
                <span>{user.name}</span>
              </button>
            )}
          </div>
        </header>

        <main className="dl-main">{children}</main>
      </div>
    </div>
  );
}
