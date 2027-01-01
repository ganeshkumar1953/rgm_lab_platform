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

const ROLE_TABS = [
  { key: "student", label: "Student", icon: "school" },
  { key: "faculty", label: "Faculty", icon: "co_present" },
  { key: "hod", label: "HOD", icon: "admin_panel_settings" },
  { key: "admin", label: "Admin", icon: "shield_person" },
];

const ROLE_META = {
  student: {
    placeholder: "e.g. 24091A0579 or 24091a0579@rgmcet.edu.in",
    hint: "Use your registration number or @rgmcet.edu.in email.",
  },
  faculty: {
    placeholder: "Faculty email, mobile number, or ID",
    hint: "Sign in with your registered college email or mobile.",
  },
  hod: {
    placeholder: "HOD email or faculty ID",
    hint: "HOD-specific portal view is coming soon; Faculty/Admin credentials work here.",
  },
  admin: {
    placeholder: "Admin ID or email",
    hint: "Administrator sign-in for lab, roster, and schedule management.",
  },
};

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
  const [roleTab, setRoleTab] = useState("student");
  const [mode, setMode] = useState("login"); // "login" | "activate" | "reset" | "force_change"
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [pendingToken, setPendingToken] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [sendingOtc, setSendingOtc] = useState(false);
  const [otcCooldown, setOtcCooldown] = useState(0);
  const [fieldErrors, setFieldErrors] = useState({});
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
    setFieldErrors({});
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
    setShowConfirmPassword(false);
    setOtcCooldown(0);
  }

  function switchRoleTab(nextTab) {
    setRoleTab(nextTab);
    setFieldErrors({});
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

    const nextFieldErrors = {};
    if (!identifier.trim()) {
      nextFieldErrors.identifier = "Enter your registration number, email, or ID.";
    }
    if (!password) {
      nextFieldErrors.password = "Enter your password.";
    }
    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      return;
    }
    setFieldErrors({});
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
        setShowConfirmPassword(false);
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
      setFieldErrors({
        identifier: "Enter your student registration number or college email first.",
      });
      return;
    }
    setFieldErrors({});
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

    const nextFieldErrors = {};
    if (!identifier.trim()) {
      nextFieldErrors.identifier =
        "Enter your registration number, college email, or faculty contact.";
    }
    if (code.trim().length < 4) {
      nextFieldErrors.code = "Enter the one-time code.";
    }

    const checks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);
    if (!checks.allValid) {
      const failing = checks.items.filter((i) => !i.ok).map((i) => i.label);
      nextFieldErrors.newPassword = `Password requirements not met: ${failing.join("; ")}.`;
    }

    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      return;
    }

    setFieldErrors({});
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

    const nextFieldErrors = {};
    if (!currentPassword) {
      nextFieldErrors.currentPassword = "Enter your current temporary password.";
    }

    const checks = evaluatePasswordChecks(newPassword, confirmPassword, identifier);
    if (!checks.allValid) {
      const failing = checks.items.filter((i) => !i.ok).map((i) => i.label);
      nextFieldErrors.newPassword = `Password requirements not met: ${failing.join("; ")}.`;
    }

    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      return;
    }

    setFieldErrors({});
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
  const roleMeta = ROLE_META[roleTab] || ROLE_META.student;
  const tileIcon =
    mode === "login"
      ? "login"
      : mode === "force_change"
        ? "lock_reset"
        : "key";

  return (
    <div className="st-auth-shell">
      <div className="st-auth-bg" aria-hidden="true">
        <svg viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice">
          <circle
            cx="720"
            cy="450"
            r="320"
            fill="none"
            stroke="#B89A5A"
            strokeWidth="1.2"
            strokeOpacity="0.16"
          />
          <circle
            cx="720"
            cy="450"
            r="440"
            fill="none"
            stroke="#B89A5A"
            strokeWidth="1.2"
            strokeOpacity="0.10"
          />
        </svg>
        <div className="st-auth-cloud st-auth-cloud-1" />
        <div className="st-auth-cloud st-auth-cloud-2" />
        <div className="st-auth-cloud st-auth-cloud-3" />
        <div className="st-auth-cloud st-auth-cloud-4" />
      </div>

      <header className="st-auth-topbar">
        <div className="st-auth-brand">
          <img
            src="/cse_logo.png"
            alt="Dept. of CSE"
            style={{ width: 34, height: 34, objectFit: "contain" }}
          />
          <div>
            <div className="st-auth-brand-title">RGMCET</div>
            <div className="st-auth-brand-sub">Virtual Programming Lab</div>
          </div>
        </div>
      </header>

      <main className="st-auth-main">
        <section className="st-auth-card">
          {mode !== "login" && (
            <button
              type="button"
              className="st-back-btn"
              onClick={
                mode === "force_change"
                  ? handleCancelForceChange
                  : () => switchMode("login")
              }
            >
              <span className="material-symbols-outlined">arrow_back</span>
              Back to Sign In
            </button>
          )}

          <div className="st-auth-tile" aria-hidden="true">
            <span className="material-symbols-outlined">{tileIcon}</span>
          </div>

          {mode === "login" && (
            <>
              <h1 className="st-auth-heading">Sign in to Virtual Lab</h1>
              <p className="st-auth-subtitle">
                Rajeev Gandhi Memorial College of Engineering &amp; Technology
              </p>

              <div className="st-role-switcher" role="tablist" aria-label="Portal role">
                {ROLE_TABS.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    role="tab"
                    aria-selected={roleTab === t.key}
                    className={`st-role-btn ${roleTab === t.key ? "st-role-btn-active" : ""}`}
                    onClick={() => switchRoleTab(t.key)}
                  >
                    <span className="material-symbols-outlined">{t.icon}</span>
                    <span>{t.label}</span>
                  </button>
                ))}
              </div>

              {roleTab === "hod" && (
                <div className="st-alert st-alert-info" role="status">
                  HOD dashboard view is scheduled in a later batch. If you have Faculty
                  or Admin credentials, you can still sign in below.
                </div>
              )}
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

              <form onSubmit={handleLogin} className="st-auth-form" noValidate>
                <div className="st-field">
                  <label className="st-field-label" htmlFor="login-identifier">
                    Registration No. / Email / ID
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      person
                    </span>
                    <input
                      id="login-identifier"
                      className={`st-input ${fieldErrors.identifier ? "st-input-error" : ""}`}
                      type="text"
                      value={identifier}
                      onChange={(e) => setIdentifier(e.target.value)}
                      placeholder={roleMeta.placeholder}
                      autoComplete="username"
                    />
                  </div>
                  {fieldErrors.identifier ? (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.identifier}
                    </p>
                  ) : (
                    <p className="st-field-hint">{roleMeta.hint}</p>
                  )}
                </div>

                <div className="st-field">
                  <label className="st-field-label" htmlFor="login-password">
                    Password
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      lock
                    </span>
                    <input
                      id="login-password"
                      className={`st-input st-input-with-eye ${fieldErrors.password ? "st-input-error" : ""}`}
                      type={showPassword ? "text" : "password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      autoComplete="current-password"
                    />
                    <button
                      type="button"
                      className="st-eye-btn"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                    >
                      <span className="material-symbols-outlined">
                        {showPassword ? "visibility_off" : "visibility"}
                      </span>
                    </button>
                  </div>
                  {fieldErrors.password && (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.password}
                    </p>
                  )}
                </div>

                <button
                  type="submit"
                  className="st-submit-btn"
                  disabled={submitting}
                >
                  <span>{submitting ? "Signing in..." : "Sign In"}</span>
                  <span className="material-symbols-outlined">arrow_forward</span>
                </button>
              </form>

              <div className="st-auth-links">
                <button
                  type="button"
                  className="st-link-btn"
                  onClick={() => switchMode("activate")}
                >
                  Activate Account
                </button>
                <button
                  type="button"
                  className="st-link-btn"
                  onClick={() => switchMode("reset")}
                >
                  Forgot Password?
                </button>
              </div>
            </>
          )}

          {(mode === "activate" || mode === "reset") && (
            <>
              <h1 className="st-auth-heading">
                {mode === "activate" ? "Activate Account" : "Reset Password"}
              </h1>
              <p className="st-auth-subtitle">
                Students: click Generate OTC to receive a 10-minute code at your
                @rgmcet.edu.in email.
              </p>

              <div className="st-mode-switcher" role="tablist" aria-label="Account action">
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === "activate"}
                  className={`st-role-btn ${mode === "activate" ? "st-role-btn-active" : ""}`}
                  onClick={() => switchMode("activate")}
                >
                  <span className="material-symbols-outlined">how_to_reg</span>
                  <span>Activate</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === "reset"}
                  className={`st-role-btn ${mode === "reset" ? "st-role-btn-active" : ""}`}
                  onClick={() => switchMode("reset")}
                >
                  <span className="material-symbols-outlined">lock_reset</span>
                  <span>Reset Password</span>
                </button>
              </div>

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

              <form onSubmit={handleCodePasswordSubmit} className="st-auth-form" noValidate>
                <div className="st-field">
                  <label className="st-field-label" htmlFor="code-identifier">
                    Registration No. / College Email / Contact
                  </label>
                  <div className="st-otc-row">
                    <div className="st-input-wrap">
                      <span className="material-symbols-outlined st-input-icon">
                        badge
                      </span>
                      <input
                        id="code-identifier"
                        className={`st-input ${fieldErrors.identifier ? "st-input-error" : ""}`}
                        type="text"
                        value={identifier}
                        onChange={(e) => setIdentifier(e.target.value)}
                        placeholder="e.g. 24091A0579"
                      />
                    </div>
                    <button
                      type="button"
                      className="st-otc-btn"
                      disabled={sendingOtc || otcCooldown > 0}
                      onClick={handleGenerateOtc}
                    >
                      {sendingOtc
                        ? "Sending..."
                        : otcCooldown > 0
                          ? `Resend (${otcCooldown}s)`
                          : "Generate OTC"}
                    </button>
                  </div>
                  {fieldErrors.identifier ? (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.identifier}
                    </p>
                  ) : (
                    <p className="st-field-hint">
                      Student OTCs go only to &lt;reg_no&gt;@rgmcet.edu.in (10 min, 5 tries).
                    </p>
                  )}
                </div>

                <div className="st-field">
                  <label className="st-field-label" htmlFor="one-time-code">
                    {mode === "activate"
                      ? "One-Time Activation Code"
                      : "One-Time Reset Code"}
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      pin
                    </span>
                    <input
                      id="one-time-code"
                      className={`st-input ${fieldErrors.code ? "st-input-error" : ""}`}
                      type="text"
                      value={code}
                      onChange={(e) => setCode(e.target.value)}
                      placeholder="e.g. ABCD-EFGH-JKLM"
                    />
                  </div>
                  {fieldErrors.code && (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.code}
                    </p>
                  )}
                </div>

                <div className="st-field">
                  <label className="st-field-label" htmlFor="new-password">
                    New Password
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      lock
                    </span>
                    <input
                      id="new-password"
                      className={`st-input st-input-with-eye ${fieldErrors.newPassword ? "st-input-error" : ""}`}
                      type={showPassword ? "text" : "password"}
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="At least 10 characters"
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      className="st-eye-btn"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                    >
                      <span className="material-symbols-outlined">
                        {showPassword ? "visibility_off" : "visibility"}
                      </span>
                    </button>
                  </div>
                </div>

                <div className="st-field">
                  <label className="st-field-label" htmlFor="confirm-password">
                    Confirm New Password
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      lock
                    </span>
                    <input
                      id="confirm-password"
                      className="st-input st-input-with-eye"
                      type={showConfirmPassword ? "text" : "password"}
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter new password"
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      className="st-eye-btn"
                      onClick={() => setShowConfirmPassword((v) => !v)}
                      aria-label={showConfirmPassword ? "Hide password" : "Show password"}
                    >
                      <span className="material-symbols-outlined">
                        {showConfirmPassword ? "visibility_off" : "visibility"}
                      </span>
                    </button>
                  </div>
                  {fieldErrors.newPassword && (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.newPassword}
                    </p>
                  )}
                </div>

                <ul className="st-pw-rules" aria-label="Password requirements">
                  {pwChecks.items.map((item) => (
                    <li
                      key={item.key}
                      className={`st-pw-rule ${item.ok ? "st-pw-rule-ok" : ""}`}
                    >
                      <span>{item.ok ? "✓" : "•"}</span>
                      <span>{item.label}</span>
                    </li>
                  ))}
                </ul>

                <button
                  type="submit"
                  className="st-submit-btn"
                  disabled={submitting}
                >
                  {submitting
                    ? "Submitting..."
                    : mode === "activate"
                      ? "Activate Account"
                      : "Reset Password"}
                </button>
              </form>
            </>
          )}

          {mode === "force_change" && (
            <>
              <h1 className="st-auth-heading">Change Temporary Password</h1>
              <p className="st-auth-subtitle">
                Your account ({identifier.trim()}) has a temporary password. Set a new
                strong password to continue.
              </p>

              {error && (
                <div className="st-alert st-alert-error" role="alert">
                  {error}
                </div>
              )}

              <form onSubmit={handleForcePasswordChange} className="st-auth-form" noValidate>
                <div className="st-field">
                  <label className="st-field-label" htmlFor="current-temp-password">
                    Current Temporary Password
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      key
                    </span>
                    <input
                      id="current-temp-password"
                      className={`st-input ${fieldErrors.currentPassword ? "st-input-error" : ""}`}
                      type="password"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      autoComplete="current-password"
                    />
                  </div>
                  {fieldErrors.currentPassword && (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.currentPassword}
                    </p>
                  )}
                </div>

                <div className="st-field">
                  <label className="st-field-label" htmlFor="force-new-password">
                    New Password
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      lock
                    </span>
                    <input
                      id="force-new-password"
                      className={`st-input st-input-with-eye ${fieldErrors.newPassword ? "st-input-error" : ""}`}
                      type={showPassword ? "text" : "password"}
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      placeholder="At least 10 characters"
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      className="st-eye-btn"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                    >
                      <span className="material-symbols-outlined">
                        {showPassword ? "visibility_off" : "visibility"}
                      </span>
                    </button>
                  </div>
                </div>

                <div className="st-field">
                  <label className="st-field-label" htmlFor="force-confirm-password">
                    Confirm New Password
                  </label>
                  <div className="st-input-wrap">
                    <span className="material-symbols-outlined st-input-icon">
                      lock
                    </span>
                    <input
                      id="force-confirm-password"
                      className="st-input st-input-with-eye"
                      type={showConfirmPassword ? "text" : "password"}
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter new password"
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      className="st-eye-btn"
                      onClick={() => setShowConfirmPassword((v) => !v)}
                      aria-label={showConfirmPassword ? "Hide password" : "Show password"}
                    >
                      <span className="material-symbols-outlined">
                        {showConfirmPassword ? "visibility_off" : "visibility"}
                      </span>
                    </button>
                  </div>
                  {fieldErrors.newPassword && (
                    <p className="st-field-error" role="alert">
                      {fieldErrors.newPassword}
                    </p>
                  )}
                </div>

                <ul className="st-pw-rules" aria-label="Password requirements">
                  {pwChecks.items.map((item) => (
                    <li
                      key={item.key}
                      className={`st-pw-rule ${item.ok ? "st-pw-rule-ok" : ""}`}
                    >
                      <span>{item.ok ? "✓" : "•"}</span>
                      <span>{item.label}</span>
                    </li>
                  ))}
                </ul>

                <button
                  type="submit"
                  className="st-submit-btn"
                  disabled={submitting}
                >
                  {submitting ? "Updating Password..." : "Update Password"}
                </button>
              </form>
            </>
          )}
        </section>
      </main>

      <footer className="st-auth-footer">
        Rajeev Gandhi Memorial College of Engineering &amp; Technology · Autonomous · Nandyal · © {new Date().getFullYear()}
      </footer>
    </div>
  );
}
