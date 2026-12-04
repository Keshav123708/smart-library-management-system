// Thin fetch wrapper for the SLMS REST API: attaches the JWT, refreshes it
// once on a 401, and turns error payloads into readable messages.
const API_BASE = (import.meta.env.VITE_API_URL || '/api').replace(/\/$/, '');
const ACCESS_KEY = 'slms.access';
const REFRESH_KEY = 'slms.refresh';

const storage = {
  get(key) {
    try { return window.localStorage.getItem(key); } catch { return null; }
  },
  set(key, value) {
    try {
      if (value == null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, value);
    } catch { /* storage unavailable (private mode) — keep tokens in memory only */ }
  },
};

let memoryTokens = { access: storage.get(ACCESS_KEY), refresh: storage.get(REFRESH_KEY) };
let onSessionExpired = () => {};

export function setSessionExpiredHandler(handler) {
  onSessionExpired = handler;
}

export function saveTokens({ access, refresh }) {
  memoryTokens = { access, refresh: refresh ?? memoryTokens.refresh };
  storage.set(ACCESS_KEY, memoryTokens.access);
  storage.set(REFRESH_KEY, memoryTokens.refresh);
}

export function clearTokens() {
  memoryTokens = { access: null, refresh: null };
  storage.set(ACCESS_KEY, null);
  storage.set(REFRESH_KEY, null);
}

export function getAccessToken() {
  return memoryTokens.access;
}

export function hasSession() {
  return Boolean(memoryTokens.access || memoryTokens.refresh);
}

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function messageFrom(data, status) {
  if (!data) return status >= 500 ? 'The server had a problem. Try again in a moment.' : `Request failed (${status}).`;
  if (typeof data === 'string') return data;
  if (data.detail) return data.detail;
  const first = Object.entries(data)[0];
  if (first) {
    const [field, value] = first;
    const text = Array.isArray(value) ? value[0] : value;
    return field === 'non_field_errors' ? text : `${field.replace(/_/g, ' ')}: ${text}`;
  }
  return `Request failed (${status}).`;
}

let refreshing = null;

export async function refreshAccess() {
  if (!memoryTokens.refresh) return false;
  if (!refreshing) {
    refreshing = fetch(`${API_BASE}/auth/refresh/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh: memoryTokens.refresh }),
    })
      .then(async (res) => {
        if (!res.ok) return false;
        saveTokens(await res.json());
        return true;
      })
      .catch(() => false)
      .finally(() => { refreshing = null; });
  }
  return refreshing;
}

/** Fetch a binary/CSV export with the JWT and save it with the server's file name. */
export async function download(path) {
  let res = await fetch(`${API_BASE}${path}`, { headers: { Authorization: `Bearer ${memoryTokens.access}` } });
  if (res.status === 401 && await refreshAccess()) {
    res = await fetch(`${API_BASE}${path}`, { headers: { Authorization: `Bearer ${memoryTokens.access}` } });
  }
  if (!res.ok) {
    let message = `Download failed (${res.status}).`;
    try { message = (await res.json()).detail || message; } catch { /* not JSON */ }
    throw new ApiError(message, res.status, null);
  }
  const blob = await res.blob();
  const match = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '');
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = match ? match[1] : 'slms-export';
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function api(path, {
  method = 'GET', body, auth = true, retry = true,
} = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (auth && memoryTokens.access) headers.Authorization = `Bearer ${memoryTokens.access}`;

  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError('Cannot reach the SLMS server. Check your connection.', 0, null);
  }

  if (res.status === 401 && auth && retry) {
    if (await refreshAccess()) {
      return api(path, {
        method, body, auth, retry: false,
      });
    }
    clearTokens();
    onSessionExpired();
  }
  if (res.status === 204) return null;
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) throw new ApiError(messageFrom(data, res.status), res.status, data);
  return data;
}
