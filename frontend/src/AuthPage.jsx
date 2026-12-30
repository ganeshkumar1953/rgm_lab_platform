import { useState } from "react";
import {
  TOKEN_KEY,
  activateAccount,
  fetchCurrentUser,
  loginUser,
  resetPassword,
} from "./api.js";

// Mirrors COMMON_PASSWORDS in backend/auth_security.py
const COMMON_PASSWORDS = new Set([
  "password",
  "password123",
  "password1234",
  "1234567890",
  "12345678901",
  "123456789012",
  "qwerty1234",
  "qwertyuiop",
  "admin12345",
  "admin123456",
  "student123",
  "student1234",
  "faculty123",
  "faculty1234",
  "rgmcet1234",
  "rgmcet2026",
  "welcome123",
  "welcome1234",
  "letmein123",
  "iloveyou12",
  "changeme12",
  "changeme123",
  "abcdef1234",
  "abcdefghij",
  "0000000000",
  "1111111111",
  "aaaaaaaaaa",
]);

function evaluatePasswordChecks(password, confirmPassword, identifier) {
  const lowered = password.toLowerCase();
  const ident = identifier.trim().toLowerCase();
  const idPart = ident.includes("@") ? ident.split("@")[0].trim() : ident;

  const lengthOk = password.length >= 10 && password.length <= 128;
  const containsId = Boolean(idPart && idPart.length >= 3 && lowered.includes(idPart));
  const noIdOk = password.length > 0 && !containsId;
  const distinctCount = new Set(lowered).size;
  const notCommonOk =
    password.length > 0 && !COMMON_PASSWORDS.has(lowered) && distinctCount >= 4;
  const matchOk = password.length > 0 && password === confirmPassword;

  return {
    allValid: lengthOk && noIdOk && notCommonOk && matchOk,
    items: [
      { key: "len", ok: lengthOk, label: "10 to 128 characters" },
      {
        key: "noid",
        ok: noIdOk,
        label: "Does not contain your registration number, ID, or email username",
      },
      {
        key: "common",
        ok: notCommonOk,
        label: "Not a common or repetitive password (4+ distinct characters)",
      },
      { key: "match", ok: matchOk, label: "Confirmation matches new password" },
    ],
  };
}

export default function AuthPage({ onAuthenticated }) {
  const [mode, setMode] = useState("login"); // "login" | "activate" | "reset"
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function switchMode(nextMode, keepNotice = false) {
    setMode(nextMode);
    setError("");
    if (!keepNotice) {
      setNotice("");
    }
    setPassword("");
    setCode("");
    setNewPassword("");
    setConfirmPassword("");
    setShowPassword(false);
  }

  async function handleLogin(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSubmitting(true);

    try {
      const { access_token: token } = await loginUser(identifier.trim(), password);
      localStorage.setItem(TOKEN_KEY, token);
      const profile = await fetchCurrentUser(token);
      setPassword("");
      onAuthenticated(profile);
    } catch (err) {
      localStorage.removeItem(TOKEN_KEY);
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCodePasswordSubmit(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    const checks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);
    if (!checks.allValid) {
      setError("Please satisfy all strong-password requirements before continuing.");
      return;
    }

    setSubmitting(true);
    try {
      if (mode === "activate") {
        await activateAccount(identifier.trim(), code.trim(), newPassword);
        setNotice("Account activated successfully. Sign in with your new password.");
      } else {
        await resetPassword(identifier.trim(), code.trim(), newPassword);
        setNotice("Password reset successfully. Sign in with your new password.");
      }
      switchMode("login", true);
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  const pwChecks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);

  if (mode === "login") {
    return (
      <div className="page">
        <div className="card auth-card">
          <h1>College Lab Platform</h1>
          <p className="subtitle">Sign in to access your lab workspace</p>

          {notice && <div className="auth-success" role="status">{notice}</div>}
          {error && <div className="error" role="alert">{error}</div>}

          <form onSubmit={handleLogin}>
            <div className="field">
              <label htmlFor="auth-identifier">
                Registration No. / College Email / Faculty Contact
              </label>
              <input
                id="auth-identifier"
                type="text"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="e.g. 24091A0579, 24091A0579@rgmcet.edu.in, or FAC001"
                autoComplete="username"
                required
              />
              <div className="field-hint">
                Students: reg_no or reg_no@rgmcet.edu.in · Faculty: email, mobile, or FAC001
              </div>
            </div>

            <div className="field">
              <label htmlFor="auth-password">Password</label>
              <div className="pw-input-row">
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password"
                  autoComplete="current-password"
                  required
                />
                <button
                  type="button"
                  className="pw-toggle-btn"
                  onClick={() => setShowPassword((prev) => !prev)}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </div>

            <button type="submit" disabled={submitting}>
              {submitting ? "Signing in..." : "Sign In"}
            </button>
          </form>

          <div className="auth-links">
            <button
              type="button"
              className="link-btn"
              onClick={() => switchMode("activate")}
            >
              First time? Activate account with one-time code
            </button>
            <button
              type="button"
              className="link-btn"
              onClick={() => switchMode("reset")}
            >
              Forgot password? Reset with admin code
            </button>
          </div>
        </div>
      </div>
    );
  }

  const isActivate = mode === "activate";

  return (
    <div className="page">
      <div className="card auth-card">
        <h1>{isActivate ? "Activate Account" : "Reset Password"}</h1>
        <p className="subtitle">
          {isActivate
            ? "Enter your account identifier, admin-issued activation code, and a strong password"
            : "Enter your account identifier, admin-issued reset code, and a new strong password"}
        </p>

        {error && <div className="error" role="alert">{error}</div>}

        <form onSubmit={handleCodePasswordSubmit}>
          <div className="field">
            <label htmlFor="code-identifier">
              Registration No. / College Email / Faculty Contact
            </label>
            <input
              id="code-identifier"
              type="text"
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              placeholder="e.g. 24091A0579 or 24091A0579@rgmcet.edu.in"
              autoComplete="username"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="one-time-code">
              {isActivate ? "One-Time Activation Code" : "One-Time Reset Code"}
            </label>
            <input
              id="one-time-code"
              type="text"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="e.g. ABCD-EFGH-JKLM"
              autoComplete="one-time-code"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="new-password">New Password</label>
            <div className="pw-input-row">
              <input
                id="new-password"
                type={showPassword ? "text" : "password"}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="At least 10 characters"
                autoComplete="new-password"
                required
              />
              <button
                type="button"
                className="pw-toggle-btn"
                onClick={() => setShowPassword((prev) => !prev)}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>
          </div>

          <div className="field">
            <label htmlFor="confirm-password">Confirm New Password</label>
            <input
              id="confirm-password"
              type={showPassword ? "text" : "password"}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter new password"
              autoComplete="new-password"
              required
            />
          </div>

          <ul className="pw-hints" aria-label="Password requirements">
            {pwChecks.items.map((item) => (
              <li
                key={item.key}
                className={`pw-hint-item ${item.ok ? "pw-hint-ok" : "pw-hint-pending"}`}
              >
                <span aria-hidden="true">{item.ok ? "✓" : "•"}</span>
                <span>{item.label}</span>
              </li>
            ))}
          </ul>

          <button
            type="submit"
            disabled={
              submitting ||
              !identifier.trim() ||
              code.trim().length < 4 ||
              !pwChecks.allValid
            }
          >
            {submitting
              ? isActivate
                ? "Activating..."
                : "Resetting..."
              : isActivate
                ? "Activate Account"
                : "Reset Password"}
          </button>
        </form>

        <div className="auth-links">
          <button
            type="button"
            className="link-btn"
            onClick={() => switchMode("login")}
          >
            ← Back to Sign In
          </button>
        </div>
      </div>
    </div>
  );
}
