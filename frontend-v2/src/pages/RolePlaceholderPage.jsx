import { useNavigate } from "react-router-dom";
import { useDemoAuth } from "../context/DemoAuthContext.jsx";

const ROLE_META = {
  student: { label: "Student Portal", icon: "school" },
  faculty: { label: "Faculty Portal", icon: "co_present" },
  hod: { label: "HOD Portal", icon: "supervisor_account" },
  admin: { label: "Admin Portal", icon: "admin_panel_settings" },
};

export default function RolePlaceholderPage({ role }) {
  const { user, signOut } = useDemoAuth();
  const navigate = useNavigate();
  const meta = ROLE_META[role] || ROLE_META.student;

  function handleSignOut() {
    signOut();
    navigate("/");
  }

  return (
    <div className="min-h-screen bg-gradient-to-b from-surface-container-high via-surface to-surface-container-lowest flex flex-col items-center justify-center p-gutter-lg text-on-surface">
      <div className="login-card-surface w-full bg-surface-container-lowest border border-outline-variant/60 p-gutter-lg flex flex-col items-center text-center gap-gutter-md">
        <div className="card-top-tile border border-outline-variant/50 inline-flex items-center justify-center text-primary">
          <span className="material-symbols-outlined text-headline-md" aria-hidden="true">
            {meta.icon}
          </span>
        </div>

        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-secondary-container text-on-secondary-container font-label text-label-md">
          {meta.label}
        </span>

        <div>
          <h1 className="font-headline font-bold text-headline-md text-primary">
            Signed in as {user?.name || meta.label}
          </h1>
          <p className="mt-1 font-mono text-mono-md text-on-surface-variant">
            {user?.identifier || "demo@rgmcet.edu.in"}
          </p>
        </div>

        <p className="font-body text-body-md text-on-surface-variant">
          Placeholder route for <code className="font-mono text-mono-sm">/{role}</code>.
          Screens for this portal will be added in upcoming steps.
        </p>

        <button
          type="button"
          onClick={handleSignOut}
          className="w-full min-h-11 inline-flex items-center justify-center gap-2 px-4 py-2 rounded bg-primary text-on-primary font-label text-label-lg hover:bg-primary-container transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
        >
          <span className="material-symbols-outlined text-title-md" aria-hidden="true">
            logout
          </span>
          <span>Sign Out</span>
        </button>
      </div>
    </div>
  );
}
