// Small helper module for calling the FastAPI backend
const API_BASE_URL = "http://localhost:8000";

export const TOKEN_KEY = "lab_platform_token";

/**
 * Call POST /login with registration number and password.
 * Returns the parsed JSON response containing access_token.
 */
export async function loginUser(regNo, password) {
  const response = await fetch(`${API_BASE_URL}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reg_no: regNo, password }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || "Login failed");
  }
  return data;
}

/**
 * Call GET /me with the stored JWT to fetch the logged-in user's profile.
 */
export async function fetchCurrentUser(token) {
  const response = await fetch(`${API_BASE_URL}/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || "Failed to load user profile");
  }
  return data;
}

/**
 * Call POST /run with the stored JWT to execute code on the backend.
 * Returns { stdout, stderr, exit_code }.
 */
export async function runCode(token, language, code) {
  const response = await fetch(`${API_BASE_URL}/run`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ language, code }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || "Failed to run code");
  }
  return data;
}
