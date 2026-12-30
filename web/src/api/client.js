import axios from 'axios';
import { appToast } from '../components/ToastProvider';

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

const IST_TIMEZONE = 'Asia/Kolkata';

function _getIstParts(ts) {
  const d = parseUtcDate(ts);
  if (Number.isNaN(d.getTime())) return null;
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: IST_TIMEZONE,
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: true,
  }).formatToParts(d);
  const map = {};
  parts.forEach((p) => {
    map[p.type] = p.value;
  });
  return map;
}

/**
 * Format date in India Standard Time (IST / Asia/Kolkata) as "dd-mm-yyyy EEE" (e.g. "28-12-2026 Mon").
 */
export function formatDatePart(ts) {
  const p = _getIstParts(ts);
  if (!p) return '—';
  return `${p.day}-${p.month}-${p.year} ${p.weekday || ''}`.trim();
}

/**
 * Format time in India Standard Time (IST / Asia/Kolkata) as "hh:mm:ss AM/PM" (e.g. "12:11:07 PM").
 */
export function formatTimePart(ts) {
  const p = _getIstParts(ts);
  if (!p) return '—';
  const ampm = String(p.dayPeriod || '').toUpperCase();
  return `${p.hour}:${p.minute}:${p.second} ${ampm}`.trim();
}

/**
 * Format full timestamp in India Standard Time (IST / Asia/Kolkata) as "dd-mm-yyyy EEE hh:mm:ss AM/PM".
 */
export function formatDateTime(ts) {
  const p = _getIstParts(ts);
  if (!p) return '—';
  return `${formatDatePart(ts)} ${formatTimePart(ts)}`;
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
  const tid = appToast.progress(null, 'Downloading in background...', fallbackFilename, 8);
  try {
    const res = await api.get(path, {
      params,
      responseType: 'blob',
      timeout: 180000,
      onDownloadProgress: (evt) => {
        if (evt.total && evt.total > 0) {
          const pct = Math.min(98, Math.max(10, Math.round((evt.loaded / evt.total) * 100)));
          appToast.progress(tid, 'Downloading in background...', `${fallbackFilename} (${pct}%)`, pct);
        } else {
          const kb = Math.round((evt.loaded || 0) / 1024);
          appToast.progress(tid, 'Downloading in background...', `${fallbackFilename} · ${kb} KB received`, 55);
        }
      },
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
    appToast.update(tid, {
      type: 'success',
      title: 'Download ready',
      message: filename,
      progress: 100,
    });
  } catch (err) {
    let errText = err?.message || fallbackFilename;
    if (err?.response?.data instanceof Blob) {
      try {
        const rawText = await err.response.data.text();
        const parsed = JSON.parse(rawText);
        if (parsed?.detail) errText = parsed.detail;
      } catch {
        // ignore blob parse error
      }
    } else if (err?.response?.data?.detail) {
      errText = err.response.data.detail;
    }
    appToast.update(tid, {
      type: 'error',
      title: 'Download failed',
      message: errText,
      duration: 8500,
    });
    throw err;
  }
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

const MUTATING_METHODS = new Set(['post', 'put', 'patch', 'delete']);

function _describeAction(method, url = '') {
  const u = String(url).toLowerCase();
  if (u.includes('/vehicles/bulk')) return ['Importing CSV / Excel...', 'Bulk import completed'];
  if (u.includes('/vehicles')) return [method === 'delete' ? 'Deleting vehicle...' : 'Saving vehicle...', method === 'delete' ? 'Vehicle deleted' : 'Vehicle saved'];
  if (u.includes('/residents/map-plate')) return ['Mapping plate to resident...', 'Plate mapped to resident'];
  if (u.includes('/residents')) return [method === 'delete' ? 'Deleting member...' : 'Saving member...', method === 'delete' ? 'Member deleted' : 'Member saved'];
  if (u.includes('/cameras/check-all')) return ['Checking all cameras...', 'Camera health check complete'];
  if (u.includes('/cameras/') && u.includes('/test')) return ['Testing camera stream...', 'Camera test completed'];
  if (u.includes('/cameras/test-url')) return ['Probing RTSP / camera URL...', 'Camera URL reachable'];
  if (u.includes('/cameras/') && u.includes('/roi')) return ['Saving ROI zones...', 'ROI zones updated'];
  if (u.includes('/cameras')) return [method === 'delete' ? 'Removing camera...' : 'Saving camera...', method === 'delete' ? 'Camera removed' : 'Camera saved'];
  if (u.includes('/barrier/test')) return ['Testing boom barrier...', 'Barrier test executed'];
  if (u.includes('/barrier/')) return ['Sending barrier command...', 'Barrier command sent'];
  if (u.includes('/companies')) return [method === 'delete' ? 'Deleting company/logo...' : 'Saving company logo...', method === 'delete' ? 'Company/logo deleted' : 'Company logo saved'];
  if (u.includes('/tunnel/install')) return ['Installing Cloudflare tunnel...', 'Tunnel binary installed'];
  if (u.includes('/tunnel/quick-start')) return ['Starting Instant Internet URL...', 'Internet URL ready'];
  if (u.includes('/tunnel/config')) return ['Updating tunnel settings...', 'Tunnel settings saved'];
  if (u.includes('/settings')) return ['Saving system settings...', 'Settings saved'];
  if (u.includes('/system/service/toggle')) return ['Updating service state...', 'Service state updated'];
  if (u.includes('/system/cache/clear')) return ['Clearing runtime caches...', 'Caches cleared'];
  if (u.includes('/system/restart')) return ['Restarting EdgeGate...', 'Fresh restart initiated'];
  if (u.includes('/system/retention/purge')) return ['Running storage cleanup...', 'Storage cleanup completed'];
  if (u.includes('/system/license')) return ['Activating AMC license...', 'License updated'];
  if (u.includes('/scans/') && u.includes('/confirm')) return ['Confirming entry & opening barrier...', 'Entry confirmed'];
  if (u.includes('/scans/') && u.includes('/reject')) return ['Rejecting vehicle entry...', 'Entry rejected'];
  if (u.includes('/scans') || u.includes('/analysis/delete')) return ['Deleting scan logs...', 'Scan logs deleted'];
  if (u.includes('/auth/login')) return ['Signing in...', 'Signed in successfully'];
  if (u.includes('/auth/setup')) return ['Creating Admin account...', 'Setup completed'];
  if (u.includes('/auth/forgot-password')) return ['Generating recovery OTP...', 'Recovery OTP processed'];
  if (u.includes('/auth/reset-password')) return ['Verifying OTP & resetting password...', 'Password reset successfully'];
  if (u.includes('/auth/change-password')) return ['Updating password...', 'Password updated'];
  if (u.includes('/auth/admin-reset')) return ['Resetting user password...', 'User password updated'];
  if (u.includes('/test/simulate-scan')) return ['Running AI scan test...', 'AI scan test completed'];
  return ['Processing request...', 'Action completed'];
}

api.interceptors.request.use((config) => {
  const token = getToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  const m = String(config.method || 'get').toLowerCase();
  if (MUTATING_METHODS.has(m) && !config.silentToast) {
    const [pendingTitle, successTitle] = _describeAction(m, config.url);
    config._toastSuccessTitle = successTitle;
    config._toastId = appToast.pending(pendingTitle);
  }
  return config;
});

api.interceptors.response.use(
  (res) => {
    const tid = res.config?._toastId;
    if (tid) {
      const data = res.data || {};
      const softFail =
        data.accepted === false ||
        data.connected === false ||
        data.status === 'ERROR' ||
        (data.running === false && data.last_error);
      if (softFail) {
        appToast.update(tid, {
          type: 'error',
          title: 'Action failed',
          message: data.error || data.last_error || data.detail || data.message || 'Check device/camera connection.',
        });
      } else {
        const msg =
          typeof data.message === 'string' && data.message.trim()
            ? data.message.trim()
            : '';
        appToast.update(tid, {
          type: 'success',
          title: res.config?._toastSuccessTitle || 'Success',
          message: msg,
        });
      }
    }
    return res;
  },
  (err) => {
    if (err.response?.status === 401 && !err.config?.url?.includes('/auth/login')) {
      clearAuthSession();
      window.dispatchEvent(new CustomEvent('anpr:unauthorized'));
    }
    const tid = err.config?._toastId;
    const detail =
      err.response?.data?.detail ||
      err.response?.data?.message ||
      err.message ||
      'Request failed';
    if (tid) {
      appToast.update(tid, {
        type: 'error',
        title: 'Action failed',
        message: typeof detail === 'string' ? detail : JSON.stringify(detail),
      });
    } else if (!err.config?.silentToast && err.response?.status !== 401) {
      appToast.error('Request failed', typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return Promise.reject(err);
  }
);

export default api;
