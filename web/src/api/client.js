import axios from 'axios';

const TOKEN_KEY = 'anpr_jwt_token';
const USER_KEY = 'anpr_user_profile';
const SERVER_URL_KEY = 'anpr_server_url';
const REMEMBER_CREDS_KEY = 'edgegate_remember_creds_v1';

const WEEKDAYS_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

export function getSavedServerUrl() {
  return (localStorage.getItem(SERVER_URL_KEY) || '').trim().replace(/\/+$/, '');
}

export function setSavedServerUrl(url) {
  const cleaned = (url || '').trim().replace(/\/+$/, '');
  if (!cleaned) {
    localStorage.removeItem(SERVER_URL_KEY);
  } else {
    localStorage.setItem(SERVER_URL_KEY, cleaned);
  }
  api.defaults.baseURL = cleaned || '';
}

export function getToken() {
  // Remove any legacy localStorage token so closing browser/screen always requires re-login
  try {
    if (localStorage.getItem(TOKEN_KEY)) localStorage.removeItem(TOKEN_KEY);
    if (localStorage.getItem(USER_KEY)) localStorage.removeItem(USER_KEY);
  } catch {
    // ignore
  }
  return sessionStorage.getItem(TOKEN_KEY) || '';
}

export function setAuthSession(token, user) {
  sessionStorage.setItem(TOKEN_KEY, token);
  if (user) {
    sessionStorage.setItem(USER_KEY, JSON.stringify(user));
  }
}

export function getStoredUser() {
  try {
    const raw = sessionStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function clearAuthSession() {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function saveRememberedCredentials(username, password, remember) {
  try {
    if (!remember) {
      localStorage.removeItem(REMEMBER_CREDS_KEY);
      return;
    }
    const payload = JSON.stringify({ u: username || '', p: password || '' });
    localStorage.setItem(REMEMBER_CREDS_KEY, btoa(unescape(encodeURIComponent(payload))));
  } catch {
    // ignore storage errors
  }
}

export function loadRememberedCredentials() {
  try {
    const raw = localStorage.getItem(REMEMBER_CREDS_KEY);
    if (!raw) return { remember: false, username: '', password: '' };
    const decoded = JSON.parse(decodeURIComponent(escape(atob(raw))));
    return {
      remember: true,
      username: String(decoded?.u || ''),
      password: String(decoded?.p || ''),
    };
  } catch {
    return { remember: false, username: '', password: '' };
  }
}

/**
 * Parse backend UTC ISO timestamp reliably into a local Date object.
 * Ensures ISO strings lacking trailing 'Z' or '+00:00' are treated as UTC (not local).
 */
export function parseUtcDate(ts) {
  if (!ts) return new Date(NaN);
  if (ts instanceof Date) return ts;
  let s = String(ts).trim();
  if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(s)) {
    s = `${s.replace(' ', 'T')}Z`;
  }
  return new Date(s);
}

/**
 * Format date as "dd-mm-yyyy EEE" (e.g. "28-12-2026 Mon").
 */
export function formatDatePart(ts) {
  const d = parseUtcDate(ts);
  if (Number.isNaN(d.getTime())) return '—';
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const yyyy = d.getFullYear();
  const eee = WEEKDAYS_SHORT[d.getDay()] || '';
  return `${dd}-${mm}-${yyyy} ${eee}`;
}

/**
 * Format time as "hh:mm:ss AM/PM" (e.g. "12:11:07 PM").
 */
export function formatTimePart(ts) {
  const d = parseUtcDate(ts);
  if (Number.isNaN(d.getTime())) return '—';
  const h24 = d.getHours();
  const ampm = h24 >= 12 ? 'PM' : 'AM';
  const h12 = h24 % 12 || 12;
  const hh = String(h12).padStart(2, '0');
  const mi = String(d.getMinutes()).padStart(2, '0');
  const ss = String(d.getSeconds()).padStart(2, '0');
  return `${hh}:${mi}:${ss} ${ampm}`;
}

/**
 * Format full timestamp as "dd-mm-yyyy EEE hh:mm:ss AM/PM".
 */
export function formatDateTime(ts) {
  const d = parseUtcDate(ts);
  if (Number.isNaN(d.getTime())) return '—';
  return `${formatDatePart(d)} ${formatTimePart(d)}`;
}

/**
 * Format integer seconds into compact human-readable running time (e.g. "2d 04h 15m 08s").
 */
export function formatUptime(totalSeconds) {
  const s = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const days = Math.floor(s / 86400);
  const hours = Math.floor((s % 86400) / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  const hh = String(hours).padStart(2, '0');
  const mm = String(mins).padStart(2, '0');
  const ss = String(secs).padStart(2, '0');
  return days > 0 ? `${days}d ${hh}h ${mm}m ${ss}s` : `${hh}h ${mm}m ${ss}s`;
}

/**
 * Clear browser Cache Storage, sessionStorage, and cookies for a fresh reload while preserving auth/server URL.
 */
export async function clearBrowserCachesAndCookies() {
  try {
    sessionStorage.clear();
  } catch {
    // ignore
  }
  try {
    if (document.cookie) {
      document.cookie.split(';').forEach((c) => {
        const name = c.split('=')[0].trim();
        if (name) {
          document.cookie = `${name}=;expires=Thu, 01 Jan 1970 00:00:00 GMT;path=/`;
        }
      });
    }
  } catch {
    // ignore
  }
  try {
    if (typeof caches !== 'undefined' && caches.keys) {
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    }
  } catch {
    // ignore
  }
}

export function buildMediaUrl(path) {
  if (!path) return '';
  const base = getSavedServerUrl();
  const token = getToken();
  const sep = path.includes('?') ? '&' : '?';
  return `${base}${path}${token ? `${sep}token=${encodeURIComponent(token)}` : ''}`;
}

export async function downloadAuthenticatedFile(path, fallbackFilename, params = undefined) {
  const res = await api.get(path, {
    params,
    responseType: 'blob',
    timeout: 60000,
  });
  let filename = fallbackFilename;
  const disp = res.headers?.['content-disposition'] || res.headers?.['Content-Disposition'];
  if (disp) {
    const match = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(disp);
    if (match) {
      filename = decodeURIComponent(match[1] || match[2]).trim();
    }
  }
  const blobUrl = URL.createObjectURL(res.data);
  const link = document.createElement('a');
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(blobUrl), 2500);
}

export function buildWebSocketUrl() {
  const token = getToken();
  const saved = getSavedServerUrl();
  let wsBase = '';
  if (saved) {
    const parsed = new URL(saved);
    const proto = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
    wsBase = `${proto}//${parsed.host}`;
  } else {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    wsBase = `${proto}//${window.location.host}`;
  }
  return `${wsBase}/ws/events?token=${encodeURIComponent(token)}`;
}

const api = axios.create({
  baseURL: getSavedServerUrl() || '',
  timeout: 30000,
});

api.interceptors.request.use((config) => {
  const token = getToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401 && !err.config?.url?.includes('/auth/login')) {
      clearAuthSession();
      window.dispatchEvent(new CustomEvent('anpr:unauthorized'));
    }
    return Promise.reject(err);
  }
);

export default api;
