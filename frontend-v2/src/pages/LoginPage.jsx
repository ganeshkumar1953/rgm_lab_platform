import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useDemoAuth } from "../context/DemoAuthContext.jsx";

const ROLES = [
  {
    key: "student",
    label: "Student",
    icon: "school",
    heading: "Student Login",
    idLabel: "Registration number or college email",
    placeholder: "24091A0579",
    helper: null,
  },
  {
    key: "faculty",
    label: "Faculty",
    icon: "co_present",
    heading: "Faculty Login",
    idLabel: "Employee ID, email, or mobile",
    placeholder: "FAC-CSE-042",
    helper:
      "Faculty accounts are provisioned by the Dept. Admin. Contact your coordinator for password resets.",
  },
  {
    key: "hod",
    label: "HOD",
    icon: "supervisor_account",
    heading: "HOD Login",
    idLabel: "HOD email or employee ID",
    placeholder: "hod.cse@rgmcet.edu.in",
    helper:
      "HOD portal provides read-only department oversight. Credentials are issued by the Dept. Admin.",
  },
  {
    key: "admin",
    label: "Admin",
    icon: "admin_panel_settings",
    heading: "Admin Login",
    idLabel: "Administrator ID or email",
    placeholder: "admin@rgmcet.edu.in",
    helper:
      "Restricted institutional administrator access for labs, rosters, and scheduling.",
  },
];

export default function LoginPage() {
  const { signIn } = useDemoAuth();
  const navigate = useNavigate();

  // "login" | "recovery"
  const [view, setView] = useState("login");
  const [role, setRole] = useState("student");

  // Login form state
  const [userId, setUserId] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [userIdError, setUserIdError] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [loginNotice, setLoginNotice] = useState("");
  const [forgotHelper, setForgotHelper] = useState("");

  // Student 2-step Activate / Reset Password state
  const [recoveryMode, setRecoveryMode] = useState("activate"); // "activate" | "reset"
  const [recoveryStep, setRecoveryStep] = useState(1); // 1 | 2
  const [recoveryEmail, setRecoveryEmail] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [recoveryError, setRecoveryError] = useState("");
  const [recoveryInfo, setRecoveryInfo] = useState("");

  const currentRole = ROLES.find((r) => r.key === role) || ROLES[0];

  function handleSelectRole(nextRole) {
    setRole(nextRole);
    setUserIdError("");
    setPasswordError("");
    setForgotHelper("");
    setLoginNotice("");
  }

  function openRecovery(mode) {
    setRecoveryMode(mode);
    setRecoveryStep(1);
    setRecoveryEmail(userId.trim());
    setOtpCode("");
    setNewPassword("");
    setConfirmPassword("");
    setShowNewPassword(false);
    setShowConfirmPassword(false);
    setRecoveryError("");
    setRecoveryInfo("");
    setView("recovery");
  }

  function backToLogin(noticeText = "") {
    setView("login");
    setRecoveryError("");
    setRecoveryInfo("");
    if (noticeText) {
      setLoginNotice(noticeText);
    }
  }

  function handleForgotClick() {
    if (role === "student") {
      openRecovery("reset");
    } else {
      setForgotHelper(
        `Self-service reset is available for Students only. Please contact the RGMCET CSE Admin to reset a ${currentRole.label} password.`
      );
    }
  }

  function handleLoginSubmit(event) {
    event.preventDefault();
    setLoginNotice("");
    setForgotHelper("");
    let valid = true;

    if (!userId.trim()) {
      setUserIdError("Please enter your ID or email.");
      valid = false;
    } else {
      setUserIdError("");
    }

    if (!password) {
      setPasswordError("Please enter your password.");
      valid = false;
    } else {
      setPasswordError("");
    }

    if (!valid) return;

    signIn({ role, identifier: userId });
    navigate(`/${role}`);
  }

  function handleSendOtp(event) {
    event.preventDefault();
    setRecoveryError("");
    const trimmed = recoveryEmail.trim();
    if (!trimmed) {
      setRecoveryError("Enter your registration number or @rgmcet.edu.in email.");
      return;
    }
    const targetEmail = trimmed.includes("@")
      ? trimmed
      : `${trimmed.toLowerCase()}@rgmcet.edu.in`;
    setRecoveryInfo(`One-time 6-digit code sent to ${targetEmail} (demo: enter any 6 digits).`);
    setRecoveryStep(2);
  }

  function handleCompleteRecovery(event) {
    event.preventDefault();
    setRecoveryError("");

    if (!/^\d{6}$/.test(otpCode.trim())) {
      setRecoveryError("Enter the 6-digit one-time code.");
      return;
    }
    if (newPassword.length < 8) {
      setRecoveryError("Password must be at least 8 characters long.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setRecoveryError("Passwords do not match.");
      return;
    }

    setUserId(recoveryEmail.trim());
    setPassword("");
    setRole("student");
    backToLogin(
      recoveryMode === "activate"
        ? "Account activated successfully. You can now sign in with your new password."
        : "Password reset successfully. Sign in with your new password."
    );
  }

  return (
    <div className="bg-gradient-to-b from-surface-container-high via-surface to-surface-container-lowest text-on-surface font-body antialiased selection:bg-secondary-container selection:text-on-secondary-container relative overflow-x-hidden min-h-screen">
      {/* Soft Cream Clouds (lower third) & Faint Gold Arcs behind card */}
      <div aria-hidden="true" className="fixed inset-0 pointer-events-none overflow-hidden z-0">
        <svg
          className="absolute inset-0 w-full h-full"
          viewBox="0 0 1440 900"
          fill="none"
          preserveAspectRatio="xMidYMid slice"
        >
          <circle
            cx="720"
            cy="450"
            r="320"
            stroke="#B89A5A"
            strokeOpacity="0.16"
            strokeWidth="1.5"
          />
          <circle
            cx="720"
            cy="450"
            r="440"
            stroke="#B89A5A"
            strokeOpacity="0.10"
            strokeWidth="1.25"
          />
        </svg>
        <div className="absolute -bottom-24 -left-24 w-96 h-72 rounded-full bg-surface-container-lowest/75 blur-2xl" />
        <div className="absolute -bottom-28 left-1/4 w-96 h-80 rounded-full bg-surface-container-lowest/80 blur-2xl" />
        <div className="absolute -bottom-24 right-1/4 w-96 h-72 rounded-full bg-surface-container-lowest/75 blur-2xl" />
        <div className="absolute -bottom-20 -right-20 w-96 h-72 rounded-full bg-surface-container-lowest/80 blur-2xl" />
      </div>

      {/* Top Left College Brand */}
      <header className="absolute top-8 left-8 z-20 flex flex-col items-start text-left gap-gutter-xs">
        <p className="brand-title font-headline font-extrabold text-primary">RGMCET</p>
        <p className="font-body font-semibold text-body-lg text-on-surface-variant">
          Virtual Programming Lab
        </p>
      </header>

      <div className="relative z-10 min-h-screen flex flex-col justify-between px-gutter-md lg:px-gutter-xl py-gutter-md lg:py-gutter-lg max-w-6xl mx-auto">
        <main className="flex-1 flex items-center justify-center pt-24 pb-gutter-md lg:py-gutter-md">
          {view === "login" ? (
            <section
              aria-label="Portal authentication"
              className="login-card-surface w-full bg-gradient-to-b from-surface-container-low to-surface-container-lowest border border-outline-variant/60 p-gutter-lg flex flex-col gap-gutter-md"
            >
              {/* 52px Rounded White Tile */}
              <div className="flex justify-center">
                <div className="card-top-tile border border-outline-variant/50 inline-flex items-center justify-center text-primary">
                  <span
                    className="material-symbols-outlined text-headline-md"
                    aria-hidden="true"
                  >
                    login
                  </span>
                </div>
              </div>

              {/* Four Equal-Width Role Tabs on One Clean Row */}
              <nav aria-label="Portal role switcher">
                <div
                  role="tablist"
                  aria-label="Select portal role"
                  className="grid grid-cols-4 gap-1 p-1 rounded bg-surface border border-outline-variant"
                >
                  {ROLES.map((item) => {
                    const active = item.key === role;
                    return (
                      <button
                        key={item.key}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        tabIndex={active ? 0 : -1}
                        onClick={() => handleSelectRole(item.key)}
                        className={`min-h-11 min-w-0 inline-flex items-center justify-center gap-1 px-1 py-2 rounded whitespace-nowrap font-label text-[12px] leading-4 transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary ${
                          active
                            ? "bg-primary text-on-primary"
                            : "text-on-surface-variant hover:text-primary"
                        }`}
                      >
                        <span
                          className="material-symbols-outlined text-[15px] shrink-0"
                          aria-hidden="true"
                        >
                          {item.icon}
                        </span>
                        <span className="truncate">{item.label}</span>
                      </button>
                    );
                  })}
                </div>
              </nav>

              {/* Standard Sign-In Form */}
              <form
                onSubmit={handleLoginSubmit}
                className="flex flex-col gap-gutter-md w-full"
                noValidate
              >
                <h1 className="font-headline font-bold text-headline-md text-primary text-center">
                  {currentRole.heading}
                </h1>

                {loginNotice && (
                  <div
                    role="status"
                    className="rounded border border-success/30 bg-success-container/60 text-on-success-container px-3 py-2 font-body text-body-sm"
                  >
                    {loginNotice}
                  </div>
                )}

                <div className="flex flex-col gap-gutter-sm">
                  {/* User ID Field */}
                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="userid-input"
                      className="font-label text-label-lg text-on-surface"
                    >
                      {currentRole.idLabel}
                    </label>
                    <div className="relative flex items-center">
                      <span
                        className="material-symbols-outlined text-title-md text-on-surface-variant absolute left-3 pointer-events-none"
                        aria-hidden="true"
                      >
                        person
                      </span>
                      <input
                        id="userid-input"
                        type="text"
                        value={userId}
                        onChange={(e) => {
                          setUserId(e.target.value);
                          if (userIdError) setUserIdError("");
                        }}
                        placeholder={currentRole.placeholder}
                        autoComplete="username"
                        className={`w-full min-h-11 pl-10 pr-gutter-md py-2 rounded bg-surface text-on-surface border font-body text-body-md placeholder:text-on-surface-variant/70 transition-colors duration-state-change focus:outline-none focus:ring-2 focus:ring-secondary ${
                          userIdError
                            ? "border-error focus:border-error"
                            : "border-outline-variant focus:border-secondary"
                        }`}
                      />
                    </div>
                    {userIdError && (
                      <p className="font-body text-body-sm text-error" role="alert">
                        {userIdError}
                      </p>
                    )}
                  </div>

                  {/* Password Field with Eye Toggle */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <label
                        htmlFor="password-input"
                        className="font-label text-label-lg text-on-surface"
                      >
                        Password
                      </label>
                      <button
                        type="button"
                        onClick={handleForgotClick}
                        className="inline-flex items-center font-label text-label-md text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary rounded"
                      >
                        Forgot password?
                      </button>
                    </div>
                    <div className="relative flex items-center">
                      <span
                        className="material-symbols-outlined text-title-md text-on-surface-variant absolute left-3 pointer-events-none"
                        aria-hidden="true"
                      >
                        lock
                      </span>
                      <input
                        id="password-input"
                        type={showPassword ? "text" : "password"}
                        value={password}
                        onChange={(e) => {
                          setPassword(e.target.value);
                          if (passwordError) setPasswordError("");
                        }}
                        placeholder="Enter your password"
                        autoComplete="current-password"
                        className={`w-full min-h-11 pl-10 pr-12 py-2 rounded bg-surface text-on-surface border font-body text-body-md placeholder:text-on-surface-variant/70 transition-colors duration-state-change focus:outline-none focus:ring-2 focus:ring-secondary ${
                          passwordError
                            ? "border-error focus:border-error"
                            : "border-outline-variant focus:border-secondary"
                        }`}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((v) => !v)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        className="absolute right-0 inline-flex items-center justify-center w-11 h-11 rounded text-on-surface-variant hover:text-primary transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
                      >
                        <span
                          className="material-symbols-outlined text-title-md"
                          aria-hidden="true"
                        >
                          {showPassword ? "visibility_off" : "visibility"}
                        </span>
                      </button>
                    </div>
                    {passwordError && (
                      <p className="font-body text-body-sm text-error" role="alert">
                        {passwordError}
                      </p>
                    )}
                  </div>
                </div>

                {forgotHelper && (
                  <div
                    role="status"
                    className="rounded border border-outline-variant bg-surface-container px-3 py-2 font-body text-body-sm text-on-surface-variant"
                  >
                    {forgotHelper}
                  </div>
                )}

                <button
                  type="submit"
                  className="w-full min-h-11 inline-flex items-center justify-center gap-2 px-gutter-md py-2.5 rounded bg-primary text-on-primary font-label text-label-lg hover:bg-primary-container transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary shadow-sm"
                >
                  <span>Sign In</span>
                  <span
                    className="material-symbols-outlined text-title-md"
                    aria-hidden="true"
                  >
                    arrow_forward
                  </span>
                </button>

                {role === "student" ? (
                  <p className="text-center font-body text-body-sm text-on-surface-variant">
                    First time here?{" "}
                    <button
                      type="button"
                      onClick={() => openRecovery("activate")}
                      className="font-label text-label-md text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary rounded"
                    >
                      Activate account
                    </button>
                  </p>
                ) : (
                  <p className="text-center font-body text-body-sm text-on-surface-variant">
                    {currentRole.helper}
                  </p>
                )}
              </form>
            </section>
          ) : (
            <section
              aria-label="Account activation and password reset"
              className="login-card-surface w-full bg-gradient-to-b from-surface-container-low to-surface-container-lowest border border-outline-variant/60 p-gutter-lg flex flex-col gap-gutter-md"
            >
              {/* 52px Rounded White Tile with Key Icon */}
              <div className="flex justify-center">
                <div className="card-top-tile border border-outline-variant/50 inline-flex items-center justify-center text-primary">
                  <span
                    className="material-symbols-outlined text-headline-md"
                    aria-hidden="true"
                  >
                    {recoveryMode === "activate" ? "key" : "lock_reset"}
                  </span>
                </div>
              </div>

              {/* Two Equal-Width Mode Tabs */}
              <nav aria-label="Account recovery mode">
                <div
                  role="tablist"
                  aria-label="Select recovery mode"
                  className="grid grid-cols-2 gap-1 p-1 rounded bg-surface border border-outline-variant"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={recoveryMode === "activate"}
                    onClick={() => {
                      setRecoveryMode("activate");
                      setRecoveryStep(1);
                      setRecoveryError("");
                      setRecoveryInfo("");
                    }}
                    className={`min-h-11 inline-flex items-center justify-center gap-1.5 px-2 py-2 rounded whitespace-nowrap font-label text-label-md transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary ${
                      recoveryMode === "activate"
                        ? "bg-primary text-on-primary"
                        : "text-on-surface-variant hover:text-primary"
                    }`}
                  >
                    <span
                      className="material-symbols-outlined text-title-md"
                      aria-hidden="true"
                    >
                      person_check
                    </span>
                    <span>Activate</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={recoveryMode === "reset"}
                    onClick={() => {
                      setRecoveryMode("reset");
                      setRecoveryStep(1);
                      setRecoveryError("");
                      setRecoveryInfo("");
                    }}
                    className={`min-h-11 inline-flex items-center justify-center gap-1.5 px-2 py-2 rounded whitespace-nowrap font-label text-label-md transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary ${
                      recoveryMode === "reset"
                        ? "bg-primary text-on-primary"
                        : "text-on-surface-variant hover:text-primary"
                    }`}
                  >
                    <span
                      className="material-symbols-outlined text-title-md"
                      aria-hidden="true"
                    >
                      lock_reset
                    </span>
                    <span>Reset Password</span>
                  </button>
                </div>
              </nav>

              <div className="flex flex-col gap-1">
                <button
                  type="button"
                  onClick={() => backToLogin()}
                  className="inline-flex items-center gap-1.5 self-start font-label text-label-md text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary rounded"
                >
                  <span
                    className="material-symbols-outlined text-title-md"
                    aria-hidden="true"
                  >
                    arrow_back
                  </span>
                  <span>Back to Sign In</span>
                </button>
                <h1 className="font-headline font-bold text-headline-md text-primary">
                  {recoveryMode === "activate" ? "Activate Account" : "Reset Password"}
                </h1>
                <p className="font-body text-body-sm text-on-surface-variant">
                  Step {recoveryStep} of 2 ·{" "}
                  {recoveryStep === 1
                    ? "Verify your college email or roll number."
                    : "Enter the 6-digit code and set your new password."}
                </p>
              </div>

              {recoveryError && (
                <div
                  role="alert"
                  className="rounded border border-error/30 bg-error-container/70 text-on-error-container px-3 py-2 font-body text-body-sm"
                >
                  {recoveryError}
                </div>
              )}

              {recoveryInfo && (
                <div
                  role="status"
                  className="rounded border border-success/30 bg-success-container/60 text-on-success-container px-3 py-2 font-body text-body-sm"
                >
                  {recoveryInfo}
                </div>
              )}

              {recoveryStep === 1 ? (
                <form onSubmit={handleSendOtp} className="flex flex-col gap-gutter-md" noValidate>
                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="recovery-id"
                      className="font-label text-label-lg text-on-surface"
                    >
                      Registration No. or college email
                    </label>
                    <div className="relative flex items-center">
                      <span
                        className="material-symbols-outlined text-title-md text-on-surface-variant absolute left-3 pointer-events-none"
                        aria-hidden="true"
                      >
                        mail
                      </span>
                      <input
                        id="recovery-id"
                        type="text"
                        value={recoveryEmail}
                        onChange={(e) => setRecoveryEmail(e.target.value)}
                        placeholder="24091A0579 or @rgmcet.edu.in"
                        className="w-full min-h-11 pl-10 pr-gutter-md py-2 rounded bg-surface text-on-surface border border-outline-variant font-body text-body-md placeholder:text-on-surface-variant/70 focus:outline-none focus:border-secondary focus:ring-2 focus:ring-secondary"
                      />
                    </div>
                  </div>
                  <button
                    type="submit"
                    className="w-full min-h-11 inline-flex items-center justify-center gap-2 px-gutter-md py-2.5 rounded bg-primary text-on-primary font-label text-label-lg hover:bg-primary-container transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
                  >
                    <span>Send One-Time Code</span>
                    <span
                      className="material-symbols-outlined text-title-md"
                      aria-hidden="true"
                    >
                      send
                    </span>
                  </button>
                </form>
              ) : (
                <form
                  onSubmit={handleCompleteRecovery}
                  className="flex flex-col gap-gutter-sm"
                  noValidate
                >
                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="otp-input"
                      className="font-label text-label-lg text-on-surface"
                    >
                      6-digit one-time code
                    </label>
                    <input
                      id="otp-input"
                      type="text"
                      inputMode="numeric"
                      maxLength={6}
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, ""))}
                      placeholder="123456"
                      className="w-full min-h-11 px-gutter-md py-2 rounded bg-surface text-on-surface border border-outline-variant font-mono text-mono-md tracking-widest placeholder:text-on-surface-variant/60 focus:outline-none focus:border-secondary focus:ring-2 focus:ring-secondary"
                    />
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="new-pw-input"
                      className="font-label text-label-lg text-on-surface"
                    >
                      New password
                    </label>
                    <div className="relative flex items-center">
                      <span
                        className="material-symbols-outlined text-title-md text-on-surface-variant absolute left-3 pointer-events-none"
                        aria-hidden="true"
                      >
                        lock
                      </span>
                      <input
                        id="new-pw-input"
                        type={showNewPassword ? "text" : "password"}
                        value={newPassword}
                        onChange={(e) => setNewPassword(e.target.value)}
                        placeholder="Minimum 8 characters"
                        className="w-full min-h-11 pl-10 pr-12 py-2 rounded bg-surface text-on-surface border border-outline-variant font-body text-body-md focus:outline-none focus:border-secondary focus:ring-2 focus:ring-secondary"
                      />
                      <button
                        type="button"
                        onClick={() => setShowNewPassword((v) => !v)}
                        aria-label={showNewPassword ? "Hide password" : "Show password"}
                        className="absolute right-0 inline-flex items-center justify-center w-11 h-11 rounded text-on-surface-variant hover:text-primary"
                      >
                        <span className="material-symbols-outlined text-title-md" aria-hidden="true">
                          {showNewPassword ? "visibility_off" : "visibility"}
                        </span>
                      </button>
                    </div>
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="confirm-pw-input"
                      className="font-label text-label-lg text-on-surface"
                    >
                      Confirm new password
                    </label>
                    <div className="relative flex items-center">
                      <span
                        className="material-symbols-outlined text-title-md text-on-surface-variant absolute left-3 pointer-events-none"
                        aria-hidden="true"
                      >
                        verified_user
                      </span>
                      <input
                        id="confirm-pw-input"
                        type={showConfirmPassword ? "text" : "password"}
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        placeholder="Re-enter password"
                        className="w-full min-h-11 pl-10 pr-12 py-2 rounded bg-surface text-on-surface border border-outline-variant font-body text-body-md focus:outline-none focus:border-secondary focus:ring-2 focus:ring-secondary"
                      />
                      <button
                        type="button"
                        onClick={() => setShowConfirmPassword((v) => !v)}
                        aria-label={showConfirmPassword ? "Hide password" : "Show password"}
                        className="absolute right-0 inline-flex items-center justify-center w-11 h-11 rounded text-on-surface-variant hover:text-primary"
                      >
                        <span className="material-symbols-outlined text-title-md" aria-hidden="true">
                          {showConfirmPassword ? "visibility_off" : "visibility"}
                        </span>
                      </button>
                    </div>
                  </div>

                  <button
                    type="submit"
                    className="w-full min-h-11 mt-1 inline-flex items-center justify-center gap-2 px-gutter-md py-2.5 rounded bg-primary text-on-primary font-label text-label-lg hover:bg-primary-container transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
                  >
                    <span>
                      {recoveryMode === "activate"
                        ? "Complete Activation"
                        : "Reset Password"}
                    </span>
                    <span
                      className="material-symbols-outlined text-title-md"
                      aria-hidden="true"
                    >
                      check_circle
                    </span>
                  </button>
                </form>
              )}
            </section>
          )}
        </main>

        {/* Bottom Centered College Footer */}
        <footer className="text-center py-gutter-sm font-body text-body-sm text-on-surface-variant">
          Rajeev Gandhi Memorial College of Engineering &amp; Technology · Autonomous · Nandyal · © 2027
        </footer>
      </div>
    </div>
  );
}
