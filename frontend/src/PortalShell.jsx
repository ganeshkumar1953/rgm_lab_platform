import { useEffect, useState } from "react";

const COLLAPSE_KEY = "lab_platform_sidebar_collapsed";

// Simple inline line-icons keyed by nav item key (falls back to a dot)
const ICON_PATHS = {
  home: "M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  labs: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3",
  submissions: "M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM9 8h6M9 12h6M9 16h4",
  account: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
  approvals: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM8 12l3 3 5-6",
  students: "M16 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM2 20a6 6 0 0 1 12 0M12 20a6 6 0 0 1 10 0",
  progress: "M4 20V10M10 20V4M16 20v-8M22 20H2",
  users: "M16 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM2 20a6 6 0 0 1 12 0M12 20a6 6 0 0 1 10 0",
  imports: "M12 3v12M7 10l5 5 5-5M4 21h16",
  schedule: "M7 3v4M17 3v4M4 9h16M5 5h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z",
  codes: "M15 7a4 4 0 1 1-3.9 5H3v-2h8.1A4 4 0 0 1 15 7zM6 14v3M9 14v2",
  activity: "M3 12h4l3-8 4 16 3-8h4",
};

function NavIcon({ name }) {
  const d = ICON_PATHS[name] || "M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0";
  return (
    <svg
      className="nav-icon"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}

/** White pill holding the RGMCET and Dept. of CSE logos. */
export function BrandLogo({ compact = false }) {
  return (
    <div className={`brand-logo-pill ${compact ? "brand-logo-compact" : ""}`}>
      <img src="/rgm_logo.jpg" alt="RGMCET" className="brand-logo-img" />
      {!compact && <span className="brand-logo-divider" aria-hidden="true" />}
      {!compact && <img src="/cse_logo.png" alt="Dept. of CSE" className="brand-logo-img brand-logo-cse" />}
    </div>
  );
}

/** Navy hero banner with an optional right-hand info box. */
export function HeroBanner({ badge, title, subtitle, asideLabel, asideTitle, asideSub }) {
  return (
    <section className="hero-banner">
      <div className="hero-main">
        {badge && <span className="hero-badge">{badge}</span>}
        <h1 className="hero-title">{title}</h1>
        {subtitle && <p className="hero-subtitle">{subtitle}</p>}
      </div>
      {asideTitle && (
        <div className="hero-aside">
          {asideLabel && <div className="hero-aside-label">{asideLabel}</div>}
          <div className="hero-aside-title">{asideTitle}</div>
          {asideSub && <div className="hero-aside-sub">{asideSub}</div>}
        </div>
      )}
    </section>
  );
}

/**
 * Shared institutional shell: collapsible navy sidebar, top profile bar, and content area.
 * Used by Student, Faculty, and Admin portals.
 */
export default function PortalShell({
  portalLabel,
  user,
  navItems,
  activeNav,
  onSelectNav,
  onLogout,
  children,
}) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === "1");

  useEffect(() => {
    localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
  }, [collapsed]);

  const initials = (user.name || user.reg_no || "U")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");

  return (
    <div className={`app-shell ${collapsed ? "app-shell-collapsed" : ""}`}>
      <aside className="app-sidebar" aria-label={`${portalLabel} navigation`}>
        <div className="sidebar-brand-row">
          <BrandLogo compact={collapsed} />
          <button
            type="button"
            className="sidebar-toggle-btn"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? "›" : "‹"}
          </button>
        </div>

        {!collapsed && (
          <div className="sidebar-title-block">
            <div className="sidebar-app-title">College Lab Platform</div>
            <div className="sidebar-portal-label">{portalLabel}</div>
          </div>
        )}

        <nav className="app-nav">
          {navItems.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`app-nav-item ${activeNav === item.key ? "app-nav-item-active" : ""}`}
              onClick={() => onSelectNav(item.key)}
              title={item.label}
            >
              <NavIcon name={item.key} />
              {!collapsed && <span>{item.label}</span>}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          {!collapsed && (
            <div className="sidebar-user-box">
              <span className="sidebar-user-avatar" aria-hidden="true">{initials}</span>
              <div className="sidebar-user-text">
                <div className="sidebar-user-name">{user.name}</div>
                <div className="sidebar-user-id">{user.reg_no}</div>
              </div>
            </div>
          )}
          <button type="button" className="sidebar-logout-btn" onClick={onLogout} title="Logout">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
            </svg>
            {!collapsed && <span>Logout</span>}
          </button>
        </div>
      </aside>

      <div className="app-body">
        <div className="top-profile-bar">
          <button
            type="button"
            className="top-profile-chip"
            onClick={() => onSelectNav("account")}
            title="View Account"
          >
            <span className="top-profile-avatar" aria-hidden="true">{initials}</span>
            <span className="top-profile-name">{user.name}</span>
            <span className="role-badge">{user.role}</span>
          </button>
        </div>
        <main className="app-main">{children}</main>
        <footer className="app-footer">
          <strong>College Lab Platform</strong> · Department of Computer Science &amp; Engineering, RGMCET
        </footer>
      </div>
    </div>
  );
}
