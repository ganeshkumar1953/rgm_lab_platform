import { useEffect, useState } from "react";
import { TOKEN_KEY, fetchCurrentUser, loginUser } from "./api.js";
import FacultyPage from "./FacultyPage.jsx";
import StudentPage from "./StudentPage.jsx";

export default function App() {
  const [regNo, setRegNo] = useState("");
  const [password, setPassword] = useState("");
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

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
        // Token is invalid or expired; clear it so the user sees the login form
        localStorage.removeItem(TOKEN_KEY);
      })
      .finally(() => setLoading(false));
  }, []);

  async function handleLogin(event) {
    event.preventDefault();
    setError("");
    setSubmitting(true);

    try {
      // 1. Exchange credentials for a JWT
      const { access_token: token } = await loginUser(regNo.trim(), password);
      // 2. Store the token in localStorage
      localStorage.setItem(TOKEN_KEY, token);
      // 3. Call /me to get the authenticated user's name and role
      const profile = await fetchCurrentUser(token);
      setUser(profile);
      setRegNo("");
      setPassword("");
    } catch (err) {
      localStorage.removeItem(TOKEN_KEY);
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  function handleLogout() {
    localStorage.removeItem(TOKEN_KEY);
    setUser(null);
    setError("");
  }

  if (loading) {
    return (
      <div className="page">
        <div className="card">
          <p className="subtitle" style={{ marginBottom: 0 }}>
            Loading...
          </p>
        </div>
      </div>
    );
  }

  // Role-specific views after login
  if (user) {
    if (user.role === "faculty") {
      return <FacultyPage user={user} onLogout={handleLogout} />;
    }
    return <StudentPage user={user} onLogout={handleLogout} />;
  }

  // Login page shown when not authenticated
  return (
    <div className="page">
      <div className="card">
        <h1>College Lab Platform</h1>
        <p className="subtitle">Sign in with your registration number</p>

        {error && <div className="error">{error}</div>}

        <form onSubmit={handleLogin}>
          <div className="field">
            <label htmlFor="reg-no">Registration Number</label>
            <input
              id="reg-no"
              type="text"
              value={regNo}
              onChange={(e) => setRegNo(e.target.value)}
              placeholder="e.g. 24091A0579 or FAC001"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter password"
              required
            />
          </div>

          <button type="submit" disabled={submitting}>
            {submitting ? "Signing in..." : "Login"}
          </button>
        </form>
      </div>
    </div>
  );
}
