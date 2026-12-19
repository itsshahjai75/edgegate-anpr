import axios from 'axios';

const TOKEN_KEY = 'anpr_jwt_token';
const USER_KEY = 'anpr_user_profile';
const SERVER_URL_KEY = 'anpr_server_url';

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
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setAuthSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  }
}

export function getStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function clearAuthSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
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
