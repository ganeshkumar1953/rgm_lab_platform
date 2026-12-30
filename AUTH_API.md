# Authentication API Reference (`AUTH_API.md`)

Frontend developer guide for the upgraded College Lab Platform authentication system.

Base URL: `http://<host>:8000` (local: `http://localhost:8000`)

All error responses use FastAPI's JSON format:
```json
{ "detail": "Error message" }
```

---

## Key Security & Compatibility Notes

1. **No public signup:** `POST /register` does not exist (`404`). Accounts are pre-created via student import / seeding and activated with a single-use, expiring admin-issued code.
2. **`AUTH_STRICT` feature flag (default: `false`):**
   - **When `AUTH_STRICT=false` (default):** Existing unactivated accounts and faculty/admin accounts without 2FA can still log in so existing frontend screens continue working. If a faculty/admin user *has* enabled 2FA, TOTP or a recovery code is still required on login.
   - **When `AUTH_STRICT=true`:**
     - Unactivated accounts (`is_activated: false`) are blocked on `POST /login` with `403 Forbidden` (`Account activation required...`).
     - Faculty and admin accounts with `totp_enabled: false` receive a restricted token (`requires_2fa_setup: true`, `scope: "2fa_setup"`) that can **only** call `POST /auth/2fa/setup` and `POST /auth/2fa/confirm` (all other routes return `403 Forbidden`).
3. **Role-based revocable tokens:** Default access-token lifetimes are **student `5 hours` (`18,000s`)**, **faculty `4 hours` (`14,400s`)**, and **admin `30 minutes` (`1,800s`)** (overridable via `STUDENT_TOKEN_EXPIRE_MINUTES`, `FACULTY_TOKEN_EXPIRE_MINUTES`, `ADMIN_TOKEN_EXPIRE_MINUTES`, or `ACCESS_TOKEN_EXPIRE_MINUTES`). Tokens are revoked immediately on `POST /auth/logout` (`jti` denylist) and on password change, password reset, or activation (`token_version` bump).
4. **Password policy** (enforced on activation, password change, and password reset):
   - Minimum `10` characters, maximum `128` characters.
   - Must not contain the user's `reg_no` / faculty ID (or email username).
   - Common/predictable passwords are rejected (`422 Unprocessable Content`).
5. **Rate limiting & persistent lockout:**
   - Auth endpoints (`/login`, `/auth/activate`, `/auth/password-reset`) enforce a per-IP sliding-window rate limit (`AUTH_RATE_LIMIT_PER_MIN`, default `30`/min → `429 Too Many Requests`).
   - `5` consecutive failed login attempts (bad password or bad 2FA code) for the same identifier lock login for `5` minutes (`429 Too Many Requests`), persisted in SQLite across server restarts.

---

## Multi-Identifier Login

### `POST /login`
- **Role:** Public
- **Accepted `identifier` values** (legacy `reg_no` field is also accepted for backward compatibility):
  - **All users:** `reg_no` / faculty ID (case-insensitive) OR `<reg_no>@rgmcet.edu.in` (case-insensitive).
  - **Faculty & Admin additionally:** registered `email` (case-insensitive) OR registered `phone` (digits normalized, optional `+91`/spaces/dashes).
- **Request:**
  ```json
  {
    "identifier": "24091A0579@rgmcet.edu.in",
    "password": "MyStrong#Password2026",
    "totp_code": null,
    "recovery_code": null
  }
  ```
  *(Legacy format `{ "reg_no": "24091A0579", "password": "..." }` continues to work.)*
- **Response (`200 OK`):**
  ```json
  {
    "access_token": "<jwt>",
    "token_type": "bearer",
    "expires_in": 18000,
    "requires_2fa_setup": false
  }
  ```
  - Default `expires_in` by role: `student` = `18000` (5 hours), `faculty` = `14400` (4 hours), `admin` = `1800` (30 minutes).
  - If `requires_2fa_setup` is `true` (faculty/admin under `AUTH_STRICT=true` with 2FA not yet enabled), redirect the user to the 2FA setup screen and use this token to call `POST /auth/2fa/setup` and `POST /auth/2fa/confirm`, then prompt a fresh login.
- **Errors:**
  - `401 Unauthorized` — `Invalid registration number or password`
  - `401 Unauthorized` — `2FA code required` *(prompt the user for their 6-digit authenticator code or a recovery code and retry `POST /login`)*
  - `401 Unauthorized` — `Invalid 2FA or recovery code`
  - `403 Forbidden` — `Account activation required...` *(under `AUTH_STRICT=true`)*
  - `429 Too Many Requests` — account locked (5 failures → 5 min) or IP rate limit exceeded

### `GET /me`
- **Role:** Any authenticated user (requires full `"access"` token)
- **Response (`200 OK`):**
  ```json
  {
    "id": 2,
    "name": "Arun Kumar",
    "reg_no": "24091A0579",
    "role": "student",
    "email": null,
    "phone": null,
    "is_activated": true,
    "totp_enabled": false
  }
  ```

### `POST /auth/logout`
- **Role:** Any authenticated user (including `2fa_setup` tokens)
- **Notes:** Immediately revokes the current Bearer JWT (`jti`). Subsequent requests with that token return `401 Unauthorized`.
- **Response (`200 OK`):** `{ "detail": "Logged out successfully." }`

---

## Account Activation & Password Management

### `POST /auth/otc`
- **Role:** Public (students only; rate-limited)
- **Notes:** Generates a `10`-minute, single-use, bcrypt-hashed one-time code (`5` max verification attempts, `60`-second resend cooldown) and emails it **only** to `<reg_no>@rgmcet.edu.in` via Gmail SMTP (`SMTP_USER`/`SMTP_PASSWORD` in gitignored `backend/.env`). The code is never returned in the API response or logged.
- **Request:**
  ```json
  {
    "identifier": "24091A0579",
    "purpose": "activation"
  }
  ```
  (`purpose`: `"activation"` or `"password_reset"`)
- **Response (`200 OK`):** `{ "detail": "A one-time code has been sent to 24091A0579@rgmcet.edu.in. It expires in 10 minutes." }`
- **Errors:** `400 Bad Request` (non-student or unknown student), `429 Too Many Requests` (60s cooldown or IP rate limit), `502`/`503` (SMTP error or unconfigured).

### `POST /auth/activate`
- **Role:** Public (requires an admin-issued single-use, expiring activation code)
- **Request:**
  ```json
  {
    "identifier": "24091A0579",
    "code": "ABCD-EFGH-JKLM",
    "new_password": "MyStrong#Password2026"
  }
  ```
- **Response (`200 OK`):** `{ "detail": "Account activated successfully. You can now log in." }`
- **Errors:** `400 Bad Request` (invalid/used/expired code or unknown account), `422 Unprocessable Content` (password policy violation), `429 Too Many Requests`.

### `POST /auth/password-reset`
- **Role:** Public (requires an admin-issued single-use, expiring `password_reset` code)
- **Notes:** Sets the new password, revokes all previously issued tokens (`token_version` increment), and clears any active login lockout.
- **Request:**
  ```json
  {
    "identifier": "FAC001",
    "code": "WXYZ-2345-6789",
    "new_password": "NewStrong#Password2026"
  }
  ```
- **Response (`200 OK`):** `{ "detail": "Password reset successfully. Please log in." }`
- **Errors:** `400 Bad Request` (invalid/used/expired code), `422 Unprocessable Content` (weak password), `429 Too Many Requests`.

### `POST /auth/change-password`
- **Role:** Any authenticated user
- **Notes:** Verifies `current_password`, enforces password policy on `new_password`, and immediately revokes all active tokens (frontend should clear localStorage token and redirect to login).
- **Request:**
  ```json
  {
    "current_password": "OldStrong#Password2026",
    "new_password": "NewStrong#Password2027"
  }
  ```
- **Response (`200 OK`):** `{ "detail": "Password updated. Please log in again." }`
- **Errors:** `401 Unauthorized` (wrong current password), `422 Unprocessable Content` (weak new password).

---

## Two-Factor Authentication (TOTP 2FA — Faculty & Admin Only)

### `POST /auth/2fa/setup`
- **Role:** `faculty` or `admin` (accepts both normal `"access"` tokens and `"2fa_setup"` tokens)
- **Response (`200 OK`):**
  ```json
  {
    "secret": "JBSWY3DPEHPK3PXP...",
    "otpauth_uri": "otpauth://totp/RGM%20Lab%20Platform%3AFAC001?secret=...&issuer=RGM%20Lab%20Platform&digits=6&period=30"
  }
  ```
  Render `otpauth_uri` as a QR code (and show `secret` for manual entry). 2FA is not active until confirmed.

### `POST /auth/2fa/confirm`
- **Role:** `faculty` or `admin` (accepts `"access"` and `"2fa_setup"` tokens)
- **Request:** `{ "totp_code": "123456" }`
- **Response (`200 OK`):**
  ```json
  {
    "detail": "2FA enabled. Save these recovery codes securely; they will not be shown again.",
    "recovery_codes": [
      "ABCD-EF23",
      "GHJK-4567"
    ]
  }
  ```
  Returns `8` single-use recovery codes **once** (stored bcrypt-hashed).
- **Errors:** `400 Bad Request` (setup not started or invalid TOTP code), `403 Forbidden` (students).

### `POST /auth/2fa/disable`
- **Role:** `faculty` or `admin` (full `"access"` token)
- **Request:**
  ```json
  {
    "current_password": "MyStrong#Password2026",
    "totp_code": "123456",
    "recovery_code": null
  }
  ```
- **Response (`200 OK`):** `{ "detail": "2FA disabled." }`
- **Errors:** `400 Bad Request` (2FA not enabled), `401 Unauthorized` (bad password or 2FA/recovery code).

---

## Admin Auth Management Endpoints

All require an authenticated `admin` user (`403 Forbidden` otherwise).

### `POST /admin/auth/codes`
- **Request:**
  ```json
  {
    "reg_no": "24091A0579",
    "purpose": "activation",
    "ttl_minutes": 1440
  }
  ```
  (`purpose`: `"activation"` default 24h, or `"password_reset"` default 30m. Issuing a new code revokes prior unused codes of the same purpose.)
- **Response (`201 Created`):**
  ```json
  {
    "user_id": 2,
    "reg_no": "24091A0579",
    "purpose": "activation",
    "code": "ABCD-EFGH-JKLM",
    "expires_at": "2026-12-31T10:00:00"
  }
  ```

### `PATCH /admin/users/{user_id}/contact`
- **Request:** `{ "email": "priya@rgmcet.edu.in", "phone": "+91 98765 43210" }`
- **Response (`200 OK`):** Updated `UserOut`.

### `GET /admin/security-events`
- **Query Params:** `event_type` (optional), `limit` (1–200, default 50), `offset` (default 0).
- **Response (`200 OK`):** Array of secret-free `SecurityEventOut` records (`event_type`, `user_id`, `identifier`, `ip_address`, `success`, `detail`, `created_at`).

---

## Admin CLI Script (Code Issuance)

```powershell
cd d:\College_Lab_Platform\backend
.\.venv\Scripts\python.exe issue_auth_code.py --reg-no 24091A0579 --purpose activation
.\.venv\Scripts\python.exe issue_auth_code.py --reg-no FAC001 --purpose password_reset --ttl-minutes 30
```
