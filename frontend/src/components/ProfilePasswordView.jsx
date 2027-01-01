import { useState } from "react";
import { TOKEN_KEY, changePassword } from "../api.js";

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

function evaluatePassword(password, confirmPassword, identifier) {
  const lowered = password.toLowerCase();
  const ident = (identifier || "").trim().toLowerCase();
  const idPart = ident.includes("@") ? ident.split("@")[0].trim() : ident;

  const lengthOk = password.length >= 10 && password.length <= 128;
  const containsId = Boolean(idPart && idPart.length >= 3 && lowered.includes(idPart));
  const noIdOk = password.length > 0 && !containsId;
  const distinctCount = new Set(lowered).size;
  const notCommonOk =
    password.length > 0 && !COMMON_PASSWORDS.has(lowered) && distinctCount >= 4;
  const matchOk = password.length > 0 && password === confirmPassword;

  let strengthScore = 0;
  if (password.length >= 10) strengthScore += 1;
  if (/[A-Z]/.test(password) && /[a-z]/.test(password)) strengthScore += 1;
  if (/\d/.test(password)) strengthScore += 1;
  if (/[^A-Za-z0-9]/.test(password)) strengthScore += 1;

  const strengthLabel =
    !password
      ? "Enter a password"
      : strengthScore <= 1
        ? "Weak"
        : strengthScore === 2
          ? "Fair"
          : strengthScore === 3
            ? "Good"
            : "Strong";

  return {
    allValid: lengthOk && noIdOk && notCommonOk && matchOk,
    strengthScore,
    strengthLabel,
    items: [
      { key: "len", ok: lengthOk, label: "10 to 128 characters" },
      {
        key: "noid",
        ok: noIdOk,
        label: "Does not contain your registration number or ID",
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

const ROLE_ICON = {
  student: "school",
  faculty: "co_present",
  hod: "admin_panel_settings",
  admin: "shield_person",
};

/**
 * Reusable Profile & Password view matching the Stitch Profile & Password screen.
 * Shared across Student, Faculty, HOD, and Admin portals.
 */
export default function ProfilePasswordView({ user }) {
  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [changingPw, setChangingPw] = useState(false);
  const [pwMsg, setPwMsg] = useState("");
  const [pwError, setPwError] = useState("");

  const initials = (user?.name || user?.reg_no || "U")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join("");

  const roleKey = (user?.role || "student").toLowerCase();
  const roleIcon = ROLE_ICON[roleKey] || "person";
  const checks = evaluatePassword(newPw, confirmPw, user?.reg_no || user?.email || "");

  async function handleSubmit(event) {
    event.preventDefault();
    setPwMsg("");
    setPwError("");

    if (!currentPw) {
      setPwError("Enter your current password.");
      return;
    }
    if (!checks.allValid) {
      const failing = checks.items.filter((i) => !i.ok).map((i) => i.label);
      setPwError(`Password requirements not met: ${failing.join("; ")}.`);
      return;
    }

    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setPwError("Session expired. Please sign in again.");
      return;
    }

    setChangingPw(true);
    try {
      await changePassword(token, currentPw, newPw);
      setPwMsg("Password updated successfully. Use your new password on your next sign-in.");
      setCurrentPw("");
      setNewPw("");
      setConfirmPw("");
    } catch (err) {
      setPwError(err.message);
    } finally {
      setChangingPw(false);
    }
  }

  return (
    <div className="st-page-stack">
      <div className="st-page-header">
        <div>
          <h2 className="st-page-title">Profile &amp; Password</h2>
          <p className="st-page-sub">
            View your institutional account details and update your portal password.
          </p>
        </div>
      </div>

      <div className="st-profile-grid">
        <section className="st-card">
          <div className="st-card-head">
            <h3 className="st-card-title">Account Summary</h3>
            <span className="st-pill st-pill-muted">
              <span className="material-symbols-outlined">lock</span>
              Read-Only
            </span>
          </div>

          <div className="st-profile-identity">
            <div className="st-profile-avatar" aria-hidden="true">
              {initials}
            </div>
            <div>
              <div className="st-profile-name">{user?.name || "Portal User"}</div>
              <div className="st-profile-id">{user?.reg_no}</div>
              <span className="st-pill st-pill-navy" style={{ marginTop: 6 }}>
                <span className="material-symbols-outlined">{roleIcon}</span>
                {roleKey.toUpperCase()}
              </span>
            </div>
          </div>

          <div className="st-kv-list">
            {user?.email && (
              <div className="st-kv-row">
                <span className="st-kv-label">College Email</span>
                <span className="st-kv-val">{user.email}</span>
              </div>
            )}
            {user?.phone && (
              <div className="st-kv-row">
                <span className="st-kv-label">Mobile</span>
                <span className="st-kv-val">{user.phone}</span>
              </div>
            )}
            <div className="st-kv-row">
              <span className="st-kv-label">Department</span>
              <span className="st-kv-val">Computer Science &amp; Engineering (CSE)</span>
            </div>
            <div className="st-kv-row">
              <span className="st-kv-label">Program</span>
              <span className="st-kv-val">B.Tech · RGMCET</span>
            </div>
          </div>

          <div className="st-alert st-alert-info" style={{ marginTop: 14, marginBottom: 0 }}>
            Academic, department, and role details are managed by the college Admin.
            Contact the portal administrator for corrections.
          </div>
        </section>

        <section className="st-card">
          <div className="st-card-head">
            <div>
              <h3 className="st-card-title">Change Password</h3>
              <p className="st-card-sub">
                Use a strong, unique password to protect your RGMCET Virtual Programming Lab account.
              </p>
            </div>
          </div>

          {pwMsg && (
            <div className="st-alert st-alert-success" role="status">
              {pwMsg}
            </div>
          )}
          {pwError && (
            <div className="st-alert st-alert-error" role="alert">
              {pwError}
            </div>
          )}

          <form onSubmit={handleSubmit} className="st-auth-form" noValidate>
            <div className="st-field">
              <label className="st-field-label" htmlFor="pp-cur-pw">
                Current Password
              </label>
              <div className="st-input-wrap">
                <span className="material-symbols-outlined st-input-icon">lock</span>
                <input
                  id="pp-cur-pw"
                  className="st-input st-input-with-eye"
                  type={showCurrent ? "text" : "password"}
                  value={currentPw}
                  onChange={(e) => setCurrentPw(e.target.value)}
                  placeholder="Enter current password"
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  className="st-eye-btn"
                  onClick={() => setShowCurrent((v) => !v)}
                  aria-label={showCurrent ? "Hide password" : "Show password"}
                >
                  <span className="material-symbols-outlined">
                    {showCurrent ? "visibility_off" : "visibility"}
                  </span>
                </button>
              </div>
            </div>

            <div className="st-field">
              <label className="st-field-label" htmlFor="pp-new-pw">
                New Password
              </label>
              <div className="st-input-wrap">
                <span className="material-symbols-outlined st-input-icon">key</span>
                <input
                  id="pp-new-pw"
                  className="st-input st-input-with-eye"
                  type={showNew ? "text" : "password"}
                  value={newPw}
                  onChange={(e) => setNewPw(e.target.value)}
                  placeholder="At least 10 characters"
                  autoComplete="new-password"
                />
                <button
                  type="button"
                  className="st-eye-btn"
                  onClick={() => setShowNew((v) => !v)}
                  aria-label={showNew ? "Hide password" : "Show password"}
                >
                  <span className="material-symbols-outlined">
                    {showNew ? "visibility_off" : "visibility"}
                  </span>
                </button>
              </div>
              <div className="st-strength-row">
                <div className="st-strength-track">
                  <div
                    className={`st-strength-fill st-strength-${checks.strengthScore}`}
                    style={{ width: `${(checks.strengthScore / 4) * 100}%` }}
                  />
                </div>
                <span className="st-strength-label">{checks.strengthLabel}</span>
              </div>
            </div>

            <div className="st-field">
              <label className="st-field-label" htmlFor="pp-conf-pw">
                Confirm New Password
              </label>
              <div className="st-input-wrap">
                <span className="material-symbols-outlined st-input-icon">verified_user</span>
                <input
                  id="pp-conf-pw"
                  className="st-input st-input-with-eye"
                  type={showConfirm ? "text" : "password"}
                  value={confirmPw}
                  onChange={(e) => setConfirmPw(e.target.value)}
                  placeholder="Re-enter new password"
                  autoComplete="new-password"
                />
                <button
                  type="button"
                  className="st-eye-btn"
                  onClick={() => setShowConfirm((v) => !v)}
                  aria-label={showConfirm ? "Hide password" : "Show password"}
                >
                  <span className="material-symbols-outlined">
                    {showConfirm ? "visibility_off" : "visibility"}
                  </span>
                </button>
              </div>
            </div>

            <ul className="st-pw-rules" aria-label="Password Policy">
              {checks.items.map((item) => (
                <li
                  key={item.key}
                  className={`st-pw-rule ${item.ok ? "st-pw-rule-ok" : ""}`}
                >
                  <span>{item.ok ? "✓" : "•"}</span>
                  <span>{item.label}</span>
                </li>
              ))}
            </ul>

            <button type="submit" className="st-submit-btn" disabled={changingPw}>
              <span className="material-symbols-outlined">lock_reset</span>
              <span>{changingPw ? "Updating Password..." : "Update Password"}</span>
            </button>
          </form>
        </section>
      </div>
    </div>
  );
}
