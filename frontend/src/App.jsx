import { useEffect, useState } from "react";
import { TOKEN_KEY, fetchCurrentUser, logoutUser } from "./api.js";
import AdminPage from "./AdminPage.jsx";
import AuthPage from "./AuthPage.jsx";
import FacultyPage from "./FacultyPage.jsx";
import HodPage from "./HodPage.jsx";
import StudentPage from "./StudentPage.jsx";

export default function App() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  // On initial load, if a token is already saved, call /me to restore the session
  useEffect(() => {
    const savedToken = localStorage.getItem(TOKEN_KEY);
    if (!savedToken) {
      setLoading(false);
      return;
    }

    fetchCurrentUser(savedToken)
      .then((profile) => setUser(profile))
      .catch(() => {
        // Token is invalid, revoked, or expired; clear it so the user sees the login form
        localStorage.removeItem(TOKEN_KEY);
      })
      .finally(() => setLoading(false));
  }, []);

  function handleLogout() {
    const savedToken = localStorage.getItem(TOKEN_KEY);
    localStorage.removeItem(TOKEN_KEY);
    setUser(null);
    if (savedToken) {
      logoutUser(savedToken).catch(() => {});
    }
  }

  if (loading) {
    return (
      <div className="page">
        <div className="card auth-card">
          <p className="subtitle" style={{ marginBottom: 0 }}>
            Loading...
          </p>
        </div>
      </div>
    );
  }

  if (user) {
    if (user.role === "admin") {
      return <AdminPage user={user} onLogout={handleLogout} />;
    }
    if (user.role === "hod") {
      return <HodPage user={user} onLogout={handleLogout} />;
    }
    if (user.role === "faculty") {
      return <FacultyPage user={user} onLogout={handleLogout} />;
    }
    return <StudentPage user={user} onLogout={handleLogout} />;
  }

  return <AuthPage onAuthenticated={(profile) => setUser(profile)} />;
}
