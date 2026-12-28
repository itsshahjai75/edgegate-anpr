import React, { useState } from 'react';
import { Eye, EyeOff, Globe, Lock, Server, Shield } from 'lucide-react';
import api, {
  getSavedServerUrl,
  loadRememberedCredentials,
  saveRememberedCredentials,
  setAuthSession,
  setSavedServerUrl,
} from '../api/client';
import { BUILD_DATE, WEB_VERSION } from '../version';

export default function LoginPage({ onLoginSuccess, onServerUrlChanged, logoutNotice = '' }) {
  const initialRemember = loadRememberedCredentials();
  const [username, setUsername] = useState(initialRemember.username);
  const [password, setPassword] = useState(initialRemember.password);
  const [rememberMe, setRememberMe] = useState(initialRemember.remember);
  const [showPassword, setShowPassword] = useState(false);
  const [serverUrl, setServerUrl] = useState(getSavedServerUrl());
  const [showServerConfig, setShowServerConfig] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      setSavedServerUrl(serverUrl);
      const res = await api.post('/api/auth/login', { username, password });
      saveRememberedCredentials(username, password, rememberMe);
      setAuthSession(res.data.access_token, res.data.user);
      onLoginSuccess(res.data.user);
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          'Sign-in failed. Check credentials or Edge Server URL.'
      );
    } finally {
      setLoading(false);
    }
  };

  const applyServerUrl = () => {
    setSavedServerUrl(serverUrl);
    if (onServerUrlChanged) onServerUrlChanged();
  };

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/95 p-7 shadow-2xl">
        <div className="flex items-center gap-3 mb-6">
          <div className="h-11 w-11 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
            <Shield className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-white">EdgeGate ANPR</h1>
            <p className="text-xs text-slate-400">
              Autonomous Gate &amp; Boom Barrier Console
            </p>
          </div>
        </div>

        {logoutNotice && !error && (
          <div className="mb-4 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
            {logoutNotice}
          </div>
        )}

        {error && (
          <div className="mb-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">
              Username
            </label>
            <input
              type="text"
              name="username"
              autoComplete="username"
              required
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="gateadmin"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white focus:border-emerald-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">
              Password
            </label>
            <div className="relative">
              <input
                type={showPassword ? 'text' : 'password'}
                name="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 pr-10 text-sm text-white focus:border-emerald-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between text-xs">
            <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => {
                  const next = e.target.checked;
                  setRememberMe(next);
                  if (!next) saveRememberedCredentials('', '', false);
                }}
                className="rounded border-slate-600 bg-slate-950 text-emerald-500"
              />
              Remember Me (Autofill ID &amp; Password)
            </label>
            <span className="text-[11px] text-slate-500">Auto-lock: 15m idle</span>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 py-2.5 text-sm font-semibold text-slate-950 transition"
          >
            <Lock className="h-4 w-4" />
            {loading ? 'Signing in...' : 'Sign In to Gate Console'}
          </button>
        </form>

        <div className="mt-5 pt-4 border-t border-slate-800">
          <button
            type="button"
            onClick={() => setShowServerConfig((v) => !v)}
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200"
          >
            <Globe className="h-3.5 w-3.5" />
            {showServerConfig ? 'Hide Edge Server URL' : 'Change Edge Server URL (LAN / Tunnel)'}
          </button>

          {showServerConfig && (
            <div className="mt-3 space-y-2">
              <div className="flex gap-2">
                <input
                  type="text"
                  value={serverUrl}
                  onChange={(e) => setServerUrl(e.target.value)}
                  placeholder="http://192.168.1.50:18472 or https://gate.yourdomain.com"
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white font-mono"
                />
                <button
                  type="button"
                  onClick={applyServerUrl}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs font-medium text-white"
                >
                  <Server className="h-3.5 w-3.5" />
                  Apply
                </button>
              </div>
              <p className="text-[11px] text-slate-500">
                Leave blank when opened directly from the local Edge Server or Desktop App.
              </p>
            </div>
          )}
        </div>

        <div className="mt-4 text-center text-[11px] font-mono text-slate-500">
          Web Console v{WEB_VERSION} · Build {BUILD_DATE} · EdgeGate Security Systems
        </div>
      </div>
    </div>
  );
}
