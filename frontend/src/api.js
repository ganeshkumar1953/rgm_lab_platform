// Use the same host the browser opened (works on both localhost and LAN IPs)
const API_BASE_URL =
  import.meta.env.VITE_API_URL ||
  `${window.location.protocol}//${window.location.hostname}:8000`;

export const TOKEN_KEY = "lab_platform_token";

async function apiRequest(path, { method = "GET", token, body } = {}) {
  const headers = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg || JSON.stringify(item)).join("; ")
      : data.detail;
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return data;
}

/** Call POST /login with identifier (reg_no, college email, faculty email/mobile/ID) and password. */
export function loginUser(identifier, password) {
  return apiRequest("/login", {
    method: "POST",
    body: { identifier, password },
  });
}

/** Call POST /auth/activate with identifier, one-time activation code, and new password. */
export function activateAccount(identifier, code, newPassword) {
  return apiRequest("/auth/activate", {
    method: "POST",
    body: { identifier, code, new_password: newPassword },
  });
}

/** Call POST /auth/password-reset with identifier, one-time reset code, and new password. */
export function resetPassword(identifier, code, newPassword) {
  return apiRequest("/auth/password-reset", {
    method: "POST",
    body: { identifier, code, new_password: newPassword },
  });
}

/** Call POST /auth/otc to email a 10-minute student OTC to <reg_no>@rgmcet.edu.in. */
export function requestStudentOtc(identifier, purpose) {
  return apiRequest("/auth/otc", {
    method: "POST",
    body: { identifier, purpose },
  });
}

/** Call POST /auth/change-password using a normal or password_change token. */
export function changePassword(token, currentPassword, newPassword) {
  return apiRequest("/auth/change-password", {
    method: "POST",
    token,
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

/** Call POST /auth/logout to revoke the current JWT on the server. */
export function logoutUser(token) {
  return apiRequest("/auth/logout", {
    method: "POST",
    token,
  });
}

/** Call GET /me with the stored JWT to fetch the logged-in user's profile. */
export function fetchCurrentUser(token) {
  return apiRequest("/me", { token });
}

/** Call POST /run to execute Python code on the backend. */
export function runCode(token, language, code, experimentId = null) {
  const body = { language, code };
  if (experimentId !== null) {
    body.experiment_id = experimentId;
  }
  return apiRequest("/run", {
    method: "POST",
    token,
    body,
  });
}

/** Call POST /jobs to enqueue Python execution and get immediate queue position. */
export function startRunJob(token, language, code, experimentId = null) {
  const body = { language, code };
  if (experimentId !== null) {
    body.experiment_id = experimentId;
  }
  return apiRequest("/jobs", {
    method: "POST",
    token,
    body,
  });
}

/** Call GET /jobs/{job_id} to poll queued/running execution status. */
export function fetchJobStatus(token, jobId) {
  return apiRequest(`/jobs/${jobId}`, { token });
}

/** Call GET /student/session-status (student only). */
export function fetchStudentSessionStatus(token) {
  return apiRequest("/student/session-status", { token });
}

/** Call GET /experiments/{id}/draft (student only). */
export function fetchStudentDraft(token, experimentId) {
  return apiRequest(`/experiments/${experimentId}/draft`, { token });
}

/** Call PUT /experiments/{id}/draft (student only). */
export function saveStudentDraft(token, experimentId, code, result) {
  return apiRequest(`/experiments/${experimentId}/draft`, {
    method: "PUT",
    token,
    body: { code, result },
  });
}

/** Call GET /experiments (students see their status; faculty see submission counts). */
export function fetchExperiments(token) {
  return apiRequest("/experiments", { token });
}

/** Call GET /experiments/{id} (includes my_submission for students). */
export function fetchExperiment(token, experimentId) {
  return apiRequest(`/experiments/${experimentId}`, { token });
}

/** Call POST /experiments (faculty only). */
export function createExperiment(token, payload) {
  return apiRequest("/experiments", {
    method: "POST",
    token,
    body: payload,
  });
}

/** Call PATCH /experiments/{id} (faculty only) to set or edit experiment_date. */
export function updateExperimentDate(token, experimentId, experimentDate) {
  return apiRequest(`/experiments/${experimentId}`, {
    method: "PATCH",
    token,
    body: { experiment_date: experimentDate },
  });
}

/** Call POST /experiments/{id}/submit (student only; backend runs code itself). */
export function submitExperiment(token, experimentId, code, result) {
  return apiRequest(`/experiments/${experimentId}/submit`, {
    method: "POST",
    token,
    body: { code, result },
  });
}

/** Call GET /submissions (faculty only). */
export function fetchSubmissions(token, experimentId = null) {
  const query = experimentId ? `?experiment_id=${experimentId}` : "";
  return apiRequest(`/submissions${query}`, { token });
}

/** Call POST /experiments/from-file (faculty only, multipart form). */
export async function createExperimentFromFile(token, formData) {
  const response = await fetch(`${API_BASE_URL}/experiments/from-file`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg || JSON.stringify(item)).join("; ")
      : data.detail;
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return data;
}

/** Call PUT /experiments/{id}/unlock (faculty or admin). */
export function setExperimentUnlock(token, experimentId, batchId, isUnlocked) {
  return apiRequest(`/experiments/${experimentId}/unlock`, {
    method: "PUT",
    token,
    body: { batch_id: batchId, is_unlocked: isUnlocked },
  });
}

/** Call PATCH /submissions/{id}/review (faculty only). */
export function reviewSubmission(token, submissionId, status, comment, marks = null) {
  const body = { status, comment };
  if (marks !== null && marks !== "" && !Number.isNaN(Number(marks))) {
    body.marks = Number(marks);
  }
  return apiRequest(`/submissions/${submissionId}/review`, {
    method: "PATCH",
    token,
    body,
  });
}

/** Call POST /submissions/{id}/reopen (faculty only). */
export function reopenSubmission(token, submissionId, comment = "") {
  return apiRequest(`/submissions/${submissionId}/reopen`, {
    method: "POST",
    token,
    body: { comment },
  });
}

/** Call GET /submissions/{id}/mark-logs (faculty or admin). */
export function fetchMarkLogs(token, submissionId) {
  return apiRequest(`/submissions/${submissionId}/mark-logs`, { token });
}

/** Call GET /faculty/sections (faculty only). */
export function fetchFacultySections(token) {
  return apiRequest("/faculty/sections", { token });
}

/** Call GET /faculty/students (faculty only). */
export function fetchFacultyStudents(token) {
  return apiRequest("/faculty/students", { token });
}

/** Call GET /faculty/reschedules (faculty only). */
export function fetchFacultyReschedules(token) {
  return apiRequest("/faculty/reschedules", { token });
}

/** Call POST /faculty/reschedules (faculty only). */
export function createFacultyReschedule(token, payload) {
  return apiRequest("/faculty/reschedules", {
    method: "POST",
    token,
    body: payload,
  });
}

/** Call GET /students/{student_id}/record/pdf (faculty or student). */
export async function downloadStudentRecord(token, studentId, regNo) {
  const response = await fetch(`${API_BASE_URL}/students/${studentId}/record/pdf`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Failed to download record (${response.status})`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `lab_record_${regNo}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/** Call GET /record/pdf (student only) and trigger a browser download. */
export async function downloadRecord(token, regNo, labId = null) {
  const query = labId ? `?lab_id=${labId}` : "";
  const response = await fetch(`${API_BASE_URL}/record/pdf${query}`, {
    headers: { Authorization: `Bearer ${token}` },
  });

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Failed to download record (${response.status})`);
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `lab_record_${regNo}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

// --- Slice 5: Admin API helpers ---

async function apiMultipart(path, token, formData) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg || JSON.stringify(item)).join("; ")
      : data.detail;
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return data;
}

export function fetchAdminUsers(token, role = "") {
  const q = role ? `?role=${encodeURIComponent(role)}` : "";
  return apiRequest(`/admin/users${q}`, { token });
}

export function createAdminUser(token, payload) {
  return apiRequest("/admin/users", { method: "POST", token, body: payload });
}

export function updateAdminUserContact(token, userId, payload) {
  return apiRequest(`/admin/users/${userId}/contact`, { method: "PATCH", token, body: payload });
}

export function fetchAdminLabs(token) {
  return apiRequest("/admin/labs", { token });
}

export function createAdminLab(token, payload) {
  return apiRequest("/admin/labs", { method: "POST", token, body: payload });
}

export function fetchAdminBatches(token) {
  return apiRequest("/admin/batches", { token });
}

export function createAdminBatch(token, payload) {
  return apiRequest("/admin/batches", { method: "POST", token, body: payload });
}

export function fetchAdminAssignments(token) {
  return apiRequest("/admin/assignments", { token });
}

export function createAdminAssignment(token, payload) {
  return apiRequest("/admin/assignments", { method: "POST", token, body: payload });
}

export function importAdminAssignmentsFile(token, file) {
  const fd = new FormData();
  fd.append("file", file);
  return apiMultipart("/admin/assignments/import", token, fd);
}

export function importAdminRoster(token, file, batchId = null) {
  const fd = new FormData();
  fd.append("file", file);
  if (batchId) fd.append("batch_id", String(batchId));
  return apiMultipart("/admin/roster/import", token, fd);
}

export function fetchAdminTimetable(token) {
  return apiRequest("/admin/timetable", { token });
}

export function createAdminTimetableSlot(token, payload) {
  return apiRequest("/admin/timetable", { method: "POST", token, body: payload });
}

export function deleteAdminTimetableSlot(token, slotId) {
  return apiRequest(`/admin/timetable/${slotId}`, { method: "DELETE", token });
}

export function fetchAdminHolidays(token) {
  return apiRequest("/admin/holidays", { token });
}

export function createAdminHoliday(token, payload) {
  return apiRequest("/admin/holidays", { method: "POST", token, body: payload });
}

export function deleteAdminHoliday(token, holidayId) {
  return apiRequest(`/admin/holidays/${holidayId}`, { method: "DELETE", token });
}

export function fetchAdminSubstitutes(token) {
  return apiRequest("/admin/substitutes", { token });
}

export function createAdminSubstitute(token, payload) {
  return apiRequest("/admin/substitutes", { method: "POST", token, body: payload });
}

export function deleteAdminSubstitute(token, overrideId) {
  return apiRequest(`/admin/substitutes/${overrideId}`, { method: "DELETE", token });
}

export function issueAdminAuthCode(token, regNo, purpose) {
  return apiRequest("/admin/auth/codes", {
    method: "POST",
    token,
    body: { reg_no: regNo, purpose },
  });
}

export function fetchAdminProgress(token) {
  return apiRequest("/admin/progress", { token });
}

export function fetchAdminActivityLog(token, limit = 60) {
  return apiRequest(`/admin/activity-log?limit=${limit}`, { token });
}
