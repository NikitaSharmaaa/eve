/**
 * api.js
 * ------
 * All API calls to the Eve backend.
 * 
 * Automatically attaches the JWT token to every request.
 * Token is stored in localStorage after Google login.
 */

const BASE_URL = "http://localhost:8000";

// ── Token management ──────────────────────────────────────────────────────────

export function getToken() {
  return localStorage.getItem("eve_token");
}

export function setToken(token) {
  localStorage.setItem("eve_token", token);
}

export function clearToken() {
  localStorage.removeItem("eve_token");
}

export function isLoggedIn() {
  return !!getToken();
}

// ── Base fetch with auth ──────────────────────────────────────────────────────

async function apiFetch(path, options = {}) {
  const token = getToken();

  const headers = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };

  const response = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  });

  // If 401, token is invalid/expired — clear it and reload to show login
  if (response.status === 401) {
    clearToken();
    window.location.reload();
    return;
  }

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: "Unknown error" }));
    throw new Error(error.detail || `Request failed: ${response.status}`);
  }

  return response.json();
}

// ── Auth ──────────────────────────────────────────────────────────────────────

export function getLoginUrl() {
  return `${BASE_URL}/auth/login`;
}

export async function getMe() {
  return apiFetch("/auth/me");
}

export async function logout() {
  clearToken();
}

// ── Health ────────────────────────────────────────────────────────────────────

export async function getHealth() {
  return apiFetch("/api/health");
}

// ── Profile ───────────────────────────────────────────────────────────────────

export async function getProfile() {
  return apiFetch("/api/profile");
}

export async function getQuestions() {
  return apiFetch("/api/profile/questions");
}

export async function submitIntake(answers, name) {
  return apiFetch("/api/profile/intake", {
    method: "POST",
    body: JSON.stringify({ answers, name }),
  });
}

export async function deleteProfile() {
  return apiFetch("/api/profile", { method: "DELETE" });
}

// ── Symptoms ──────────────────────────────────────────────────────────────────

export async function getTodaySymptoms() {
  return apiFetch("/api/symptoms/today");
}

export async function saveSymptoms(data) {
  return apiFetch("/api/symptoms", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function getRecentSymptoms(days = 14) {
  return apiFetch(`/api/symptoms/recent?days=${days}`);
}

export async function getSymptomVocabulary() {
  return apiFetch("/api/symptoms/vocabulary");
}

// ── Insights ──────────────────────────────────────────────────────────────────

export async function getInsights(days = 14) {
  return apiFetch(`/api/insights?days=${days}`);
}

// ── Drift ─────────────────────────────────────────────────────────────────────

export async function getDrift() {
  return apiFetch("/api/drift");
}

// ── Stats ─────────────────────────────────────────────────────────────────────

export async function getStats() {
  return apiFetch("/api/stats");
}

// ── Chat ──────────────────────────────────────────────────────────────────────

export async function getChatHistory(limit = 20) {
  return apiFetch(`/api/chat/history?limit=${limit}`);
}

export async function clearChatHistory() {
  return apiFetch("/api/chat/history", { method: "DELETE" });
}

/**
 * streamChat — sends a message and streams the response token by token.
 *
 * Usage:
 *   await streamChat(
 *     message,
 *     subtypeFilter,
 *     (token) => setResponse(prev => prev + token),
 *     (sources) => setSources(sources),
 *   );
 */
export async function streamChat(message, subtypeFilter, onToken, onSources) {
  const token = getToken();

  const response = await fetch(`${BASE_URL}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message,
      subtype_filter: subtypeFilter || null,
    }),
  });

  if (!response.ok) {
    throw new Error(`Chat request failed: ${response.status}`);
  }

  const reader  = response.body.getReader();
  const decoder = new TextDecoder();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    const text  = decoder.decode(value);
    const lines = text.split("\n");

    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;

      try {
        const data = JSON.parse(line.slice(6));

        if (data.type === "meta" && onSources) {
          onSources(data.chunks);
        } else if (data.type === "token" && onToken) {
          onToken(data.text);
        } else if (data.type === "error") {
          throw new Error(data.message);
        }
      } catch (e) {
        // Skip malformed lines
      }
    }
  }
}