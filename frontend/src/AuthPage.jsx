import { useEffect, useState } from "react";
import {
  TOKEN_KEY,
  activateAccount,
  changePassword,
  fetchCurrentUser,
  loginUser,
  logoutUser,
  requestStudentOtc,
  resetPassword,
} from "./api.js";
import { BrandLogo } from "./PortalShell.jsx";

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

function AuthIcon({ kind }) {
  if (kind === "shield") {
    return (
      <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      </svg>
    );
  }
  if (kind === "key") {
    return (
      <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="7.5" cy="15.5" r="4.5" />
        <path d="M21 2l-9.6 9.6M15.5 7.5l3 3" />
      </svg>
    );
  }
  return (
    <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M22 10L12 5 2 10l10 5 10-5z" />
      <path d="M6 12v5c3 3 9 3 12 0v-5" />
    </svg>
  );
}

export default function AuthPage({ onAuthenticated }) {
  const [roleTab, setRoleTab] = useState("student"); // "student" | "faculty" | "admin"
  const [mode, setMode] = useState("login"); // "login" | "activate" | "reset" | "force_change"
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [pendingToken, setPendingToken] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [sendingOtc, setSendingOtc] = useState(false);
  const [otcCooldown, setOtcCooldown] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (otcCooldown <= 0) return;
    const timer = setTimeout(() => setOtcCooldown((s) => Math.max(0, s - 1)), 1000);
    return () => clearTimeout(timer);
  }, [otcCooldown]);

  function switchMode(nextMode, keepNotice = false) {
    setMode(nextMode);
    setError("");
    if (!keepNotice) {
      setNotice("");
    }
    setPassword("");
    setCurrentPassword("");
    setPendingToken("");
    setCode("");
    setNewPassword("");
    setConfirmPassword("");
    setShowPassword(false);
    setOtcCooldown(0);
  }

  function switchRoleTab(nextTab) {
    setRoleTab(nextTab);
    if (mode !== "login") {
      switchMode("login");
    } else {
      setError("");
      setNotice("");
      setPassword("");
      setShowPassword(false);
    }
  }

  async function handleLogin(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSubmitting(true);

    try {
      const data = await loginUser(identifier.trim(), password);
      if (data.requires_password_change) {
        setPendingToken(data.access_token);
        setCurrentPassword(password);
        setPassword("");
        setNewPassword("");
        setConfirmPassword("");
        setShowPassword(false);
        setMode("force_change");
        return;
      }
      localStorage.setItem(TOKEN_KEY, data.access_token);
      const profile = await fetchCurrentUser(data.access_token);
      setPassword("");
      onAuthenticated(profile);
    } catch (err) {
      localStorage.removeItem(TOKEN_KEY);
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleGenerateOtc() {
    if (!identifier.trim()) {
      setError("Enter your student registration number or college email first.");
      return;
    }
    setError("");
    setNotice("");
    setSendingOtc(true);
    try {
      const purpose = mode === "activate" ? "activation" : "password_reset";
      const res = await requestStudentOtc(identifier.trim(), purpose);
      setNotice(res.detail);
      setOtcCooldown(60);
    } catch (err) {
      setError(err.message);
    } finally {
      setSendingOtc(false);
    }
  }

  async function handleCodePasswordSubmit(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (!identifier.trim()) {
      setError("Enter your registration number, college email, or faculty contact.");
      return;
    }
    if (code.trim().length < 4) {
      setError("Enter the one-time code.");
      return;
    }

    const checks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);
    if (!checks.allValid) {
      const failing = checks.items.filter((i) => !i.ok).map((i) => i.label);
      setError(`Password requirements not met: ${failing.join("; ")}.`);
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

  async function handleForcePasswordChange(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (!currentPassword) {
      setError("Enter your current temporary password.");
      return;
    }

    const checks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);
    if (!checks.allValid) {
      const failing = checks.items.filter((i) => !i.ok).map((i) => i.label);
      setError(`Password requirements not met: ${failing.join("; ")}.`);
      return;
    }

    setSubmitting(true);
    try {
      await changePassword(pendingToken, currentPassword, newPassword);
      setNotice("Password changed successfully. Sign in with your new password.");
      switchMode("login", true);
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  function handleCancelForceChange() {
    if (pendingToken) {
      logoutUser(pendingToken).catch(() => {});
    }
    switchMode("login");
  }

  const pwChecks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);

  function renderShell(content) {
    return (
      <div className="auth-page">
        <header className="auth-topbar">
          <div className="auth-topbar-inner">
            <div className="auth-brand">
              <BrandLogo />
              <div className="auth-brand-text">
                <h2>College Lab Platform</h2>
                <span>Department of Computer Science &amp; Engineering</span>
              </div>
            </div>
            <nav className="auth-role-tabs" aria-label="Login role">
              {[
                { key: "student", label: "Student Login" },
                { key: "faculty", label: "Faculty Login" },
                { key: "admin", label: "Admin Login" },
              ].map((t) => (
                <button
                  key={t.key}
                  type="button"
                  className={`auth-role-tab ${roleTab === t.key && mode === "login" ? "auth-role-tab-active" : ""}`}
                  onClick={() => switchRoleTab(t.key)}
                >
                  {t.label}
                </button>
              ))}
            </nav>
          </div>
        </header>

        <main className="auth-content">{content}</main>

        <footer className="auth-footer">
          <div className="auth-footer-inner">
            <div>
              <strong>College Lab Platform</strong>
              <span className="sub">Department of Computer Science &amp; Engineering</span>
            </div>
            <div>© {new Date().getFullYear()} RGMCET. All rights reserved.</div>
          </div>
        </footer>
      </div>
    );
  }

  if (mode === "force_change") {
    return renderShell(
      <div className="auth-center-card">
        <div className="auth-card-head">
          <div className="auth-icon-badge"><AuthIcon kind="key" /></div>
          <div>
            <h1>Change Temporary Password</h1>
            <p>Your account ({identifier}) requires a new strong password.</p>
          </div>
        </div>

        {error && <div className="error" role="alert">{error}</div>}

        <form onSubmit={handleForcePasswordChange}>
          <div className="field">
            <label htmlFor="force-current-pw">Current Temporary Password</label>
            <input
              id="force-current-pw"
              type={showPassword ? "text" : "password"}
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="force-new-pw">New Password</label>
            <div className="pw-input-row">
              <input
                id="force-new-pw"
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
            <label htmlFor="force-confirm-pw">Confirm New Password</label>
            <input
              id="force-confirm-pw"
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

          <button type="submit" className="auth-submit-btn" disabled={submitting}>
            {submitting ? "Updating Password..." : "Update Password"}
          </button>
        </form>

        <div className="auth-links">
          <button type="button" className="link-btn" onClick={handleCancelForceChange}>
            ← Cancel and return to Sign In
          </button>
        </div>
      </div>
    );
  }

  if (mode === "activate" || mode === "reset") {
    const isActivate = mode === "activate";
    return renderShell(
      <div className="auth-center-card">
        <div className="auth-card-head">
          <div className="auth-icon-badge"><AuthIcon kind="key" /></div>
          <div>
            <h1>{isActivate ? "Activate Account" : "Reset Password"}</h1>
            <p>
              {isActivate
                ? "Students: click Generate OTC to receive a 10-minute code"
                : "Students: click Generate OTC to receive a 10-minute reset code"}
            </p>
          </div>
        </div>

        {notice && <div className="auth-success" role="status">{notice}</div>}
        {error && <div className="error" role="alert">{error}</div>}

        <form onSubmit={handleCodePasswordSubmit}>
          <div className="field">
            <label htmlFor="code-identifier">
              Registration No. / College Email / Faculty Contact
            </label>
            <div className="pw-input-row">
              <input
                id="code-identifier"
                type="text"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="e.g. 24091A0579 or 24091A0579@rgmcet.edu.in"
                autoComplete="username"
                required
              />
              <button
                type="button"
                className="pw-toggle-btn"
                onClick={handleGenerateOtc}
                disabled={sendingOtc || otcCooldown > 0}
                title="Send a 10-minute OTC to <reg_no>@rgmcet.edu.in"
              >
                {sendingOtc
                  ? "Sending..."
                  : otcCooldown > 0
                    ? `Resend (${otcCooldown}s)`
                    : "Generate OTC"}
              </button>
            </div>
            <div className="field-hint">
              Student OTCs are emailed only to &lt;reg_no&gt;@rgmcet.edu.in (10 min, 5 tries).
            </div>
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

          <button type="submit" className="auth-submit-btn" disabled={submitting}>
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
          <button type="button" className="link-btn" onClick={() => switchMode("login")}>
            ← Back to Sign In
          </button>
        </div>
      </div>
    );
  }

  // Faculty & Admin centered login cards
  if (roleTab === "faculty" || roleTab === "admin") {
    const isAdmin = roleTab === "admin";
    return renderShell(
      <div className="auth-center-card">
        <div className="auth-card-head">
          <div className="auth-icon-badge">
            <AuthIcon kind={isAdmin ? "shield" : "cap"} />
          </div>
          <div>
            <h1>{isAdmin ? "Administrator Login" : "Faculty Portal Login"}</h1>
            <p>
              {isAdmin
                ? "Authorized College Coordinators Only"
                : "Authorized RGMCET CSE Faculty Members Only"}
            </p>
          </div>
        </div>

        {notice && <div className="auth-success" role="status">{notice}</div>}
        {error && <div className="error" role="alert">{error}</div>}

        <form onSubmit={handleLogin}>
          <div className="field">
            <label htmlFor="auth-identifier">
              {isAdmin ? "Username or Email" : "Faculty Username"}
            </label>
            <input
              id="auth-identifier"
              type="text"
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              placeholder={
                isAdmin ? "e.g. ADMIN001" : "e.g., mskreddy@rgmcet.edu.in"
              }
              autoComplete="username"
              required
            />
          </div>

          <div className="field">
            <div className="auth-label-row">
              <label htmlFor="auth-password">Password</label>
              {!isAdmin && (
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => switchMode("reset")}
                >
                  Forgot password?
                </button>
              )}
            </div>
            <div className="pw-input-row">
              <input
                id="auth-password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={
                  isAdmin ? "Enter administrator password" : "Enter your faculty password"
                }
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
            {!isAdmin && (
              <div className="field-hint">
                First-time users will be prompted to set a personal password after signing in.
              </div>
            )}
          </div>

          <button type="submit" className="auth-submit-btn" disabled={submitting}>
            {submitting
              ? "Signing in..."
              : isAdmin
                ? "Sign In as Administrator →"
                : "Sign In to Faculty Portal →"}
          </button>
        </form>

        <div className="auth-links">
          <button type="button" className="link-btn" onClick={() => switchRoleTab("student")}>
            ← Back to Student Login
          </button>
        </div>
      </div>
    );
  }

  // Default: Student Login split card matching student_login.png
  return renderShell(
    <div className="auth-split-card">
      <section className="auth-split-left">
        <span className="auth-pill">Official College Academic Portal</span>
        <h1>College Lab Platform</h1>
        <p>
          Write, execute, and submit Python lab programs in an isolated sandbox,
          track faculty approvals, and download your official lab record PDF.
        </p>
        <div className="auth-callout">
          <strong>First-Time Student Activation</strong>
          <p style={{ margin: 0, fontSize: "0.94rem" }}>
            Use your Registration Number (e.g. <code>24091A0579</code>) or college
            email (<code>24091a0579@rgmcet.edu.in</code>) to request a one-time
            activation code and set your password.
          </p>
        </div>
      </section>

      <section className="auth-split-right">
        <h1 className="auth-form-title">Student Login</h1>
        <p className="auth-form-sub">
          Enter your college registration number or college email and password to continue.
        </p>

        {notice && <div className="auth-success" role="status">{notice}</div>}
        {error && <div className="error" role="alert">{error}</div>}

        <form onSubmit={handleLogin}>
          <div className="field">
            <label htmlFor="auth-identifier">
              User ID (College Registration Number)
            </label>
            <input
              id="auth-identifier"
              type="text"
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              placeholder="e.g., 24091A0579 or 24091a0579@rgmcet.edu.in"
              autoComplete="username"
              required
            />
          </div>

          <div className="field">
            <div className="auth-label-row">
              <label htmlFor="auth-password">Password</label>
              <button
                type="button"
                className="link-btn"
                onClick={() => switchMode("reset")}
              >
                Forgot password?
              </button>
            </div>
            <div className="pw-input-row">
              <input
                id="auth-password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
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

          <button type="submit" className="auth-submit-btn" disabled={submitting}>
            {submitting ? "Signing in..." : "Sign In to Portal →"}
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
          <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", justifyContent: "center" }}>
            <button type="button" className="link-btn" onClick={() => switchRoleTab("faculty")}>
              Faculty Login →
            </button>
            <button type="button" className="link-btn" onClick={() => switchRoleTab("admin")}>
              Admin Login →
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
