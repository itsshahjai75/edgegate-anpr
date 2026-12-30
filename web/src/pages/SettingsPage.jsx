import React, { useEffect, useState } from 'react';
import {
  Activity,
  Bell,
  Copy,
  Cpu,
  Database,
  Download,
  FileText,
  Globe,
  HardDrive,
  KeyRound,
  PauseCircle,
  PlayCircle,
  Power,
  RefreshCw,
  Save,
  ShieldCheck,
  Wifi,
} from 'lucide-react';
import api, { buildMediaUrl, clearBrowserCachesAndCookies, downloadAuthenticatedFile, formatDateTime } from '../api/client';
import { appToast } from '../components/ToastProvider';
import { BUILD_DATE, WEB_VERSION } from '../version';

export default function SettingsPage({ wsConnected, serviceStatus, onToggleService }) {
  const [health, setHealth] = useState(null);
  const [netInfo, setNetInfo] = useState(null);
  const [availablePorts, setAvailablePorts] = useState([]);
  const [pauseReason, setPauseReason] = useState('Demo Paused / Avoid Other ANPR Clash');
  const [settings, setSettings] = useState({
    service_enabled: true,
    service_disabled_reason: '',
    barrier_mode: 'MOCK',
    simulation_mode: true,
    default_cooldown_seconds: 5,
    camera_check_interval_minutes: 15,
    auto_open_threshold: 0.50,
    guard_confirm_threshold: 0.0,
    barrier_hold_seconds: 6.0,
    low_accuracy_action: 'WAIT_GUARD_REMOTE',
    reverse_logging_enabled: true,
    vehicle_only_mode: true,
    retention_days: 30,
    auto_restart_hours: 1,
    webhook_url: '',
    fcm_enabled: false,
    http_relay_url: '',
    usb_relay_port: '',
  });
  const [tunnel, setTunnel] = useState(null);
  const [tunnelHost, setTunnelHost] = useState('');
  const [tunnelToken, setTunnelToken] = useState('');
  const [tunnelBusy, setTunnelBusy] = useState('');
  const [traceLogs, setTraceLogs] = useState({ log_file: '', size_bytes: 0, lines: [] });
  const [retention, setRetention] = useState(null);
  const [licenseInfo, setLicenseInfo] = useState(null);
  const [licenseKeyInput, setLicenseKeyInput] = useState('');
  const [queueStats, setQueueStats] = useState({ pending: 0, sent: 0, failed: 0 });
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [recoveryData, setRecoveryData] = useState({ users: [], active_otp_requests: [] });
  const [resetUserId, setResetUserId] = useState('');
  const [resetUserPass, setResetUserPass] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [restartingNow, setRestartingNow] = useState(false);

  const loadAll = async () => {
    const [hRes, sRes, qRes, nRes, tRes, lRes, pRes, retRes, licRes, usrRes] = await Promise.all([
      api.get('/health'),
      api.get('/api/settings'),
      api.get('/api/alerts/queue?limit=10'),
      api.get('/api/system/network').catch(() => ({ data: null })),
      api.get('/api/tunnel/status').catch(() => ({ data: null })),
      api.get('/api/logs/trace?lines=120').catch(() => ({ data: { log_file: '', size_bytes: 0, lines: [] } })),
      api.get('/api/system/ports').catch(() => ({ data: { serial_ports: [] } })),
      api.get('/api/system/retention').catch(() => ({ data: null })),
      api.get('/api/system/license').catch(() => ({ data: null })),
      api.get('/api/auth/users').catch(() => ({ data: { users: [], active_otp_requests: [] } })),
    ]);
    setHealth(hRes.data);
    setSettings(sRes.data);
    setQueueStats(qRes.data.counts);
    if (nRes.data) setNetInfo(nRes.data);
    if (tRes.data) {
      setTunnel(tRes.data);
      setTunnelHost(tRes.data.public_hostname || '');
    }
    if (lRes.data) setTraceLogs(lRes.data);
    setAvailablePorts(pRes.data?.serial_ports || []);
    if (retRes.data) setRetention(retRes.data);
    if (licRes.data) setLicenseInfo(licRes.data);
    if (usrRes.data) {
      setRecoveryData(usrRes.data);
      if (!resetUserId && usrRes.data.users?.length) {
        const firstNonAdmin = usrRes.data.users.find((u) => u.role !== 'admin') || usrRes.data.users[0];
        if (firstNonAdmin) setResetUserId(String(firstNonAdmin.id));
      }
    }
  };

  useEffect(() => {
    loadAll();
    const onSync = (e) => {
      const d = e.detail || {};
      if (d.domain === 'settings' || d.domain === 'service' || d.event === 'settings_updated') {
        loadAll();
      }
    };
    window.addEventListener('edgegate:sync', onSync);
    return () => window.removeEventListener('edgegate:sync', onSync);
  }, []);

  const refreshTraceLogs = async () => {
    try {
      const res = await api.get('/api/logs/trace?lines=200');
      setTraceLogs(res.data);
    } catch {
      // ignore transient error
    }
  };

  const copyTraceLogs = async () => {
    try {
      await navigator.clipboard.writeText((traceLogs.lines || []).join('\n'));
      appToast.success('Trace logs copied to clipboard');
      setStatusMsg('Point-to-point trace logs copied to clipboard.');
    } catch {
      appToast.error('Clipboard unavailable', 'Use Download .log instead.');
      setErrorMsg('Clipboard unavailable; use Download .log instead.');
    }
  };

  const saveSettings = async (e) => {
    e.preventDefault();
    setStatusMsg('');
    setErrorMsg('');
    try {
      const res = await api.put('/api/settings', {
        ...settings,
        default_cooldown_seconds: Number(settings.default_cooldown_seconds) || 5,
        camera_check_interval_minutes: Number(settings.camera_check_interval_minutes) || 15,
        auto_open_threshold: Math.max(0.0, Math.min(1.0, Number(settings.auto_open_threshold ?? 0.5))),
        guard_confirm_threshold: Math.max(0.0, Math.min(0.95, Number(settings.guard_confirm_threshold ?? 0.0))),
        barrier_hold_seconds: Math.max(1.0, Math.min(120.0, Number(settings.barrier_hold_seconds ?? 6.0))),
        low_accuracy_action: settings.low_accuracy_action || 'WAIT_GUARD_REMOTE',
        retention_days: Math.max(1, Math.min(365, Number(settings.retention_days ?? 30))),
        auto_restart_hours: [0, 1, 3, 6, 9, 12].includes(Number(settings.auto_restart_hours))
          ? Number(settings.auto_restart_hours)
          : 1,
      });
      setSettings(res.data);
      setStatusMsg('Edge system settings saved.');
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to update settings.');
    }
  };

  const handleInstallCloudflared = async () => {
    setTunnelBusy('install');
    setStatusMsg('');
    setErrorMsg('');
    const tid = appToast.progress(
      null,
      'Installing Cloudflare Tunnel...',
      'Downloading official cloudflared binary in the background...',
      25
    );
    try {
      const res = await api.post('/api/tunnel/install', {}, { silentToast: true, timeout: 120000 });
      setTunnel(res.data);
      const okText = 'Official cloudflared installed! You can now start an Instant Internet URL or Permanent Domain Tunnel.';
      setStatusMsg(okText);
      appToast.update(tid, { type: 'success', title: 'Cloudflared Installed', message: okText, progress: 100 });
    } catch (err) {
      const detail = err.response?.data?.detail || err.message || 'Failed to install cloudflared.';
      setErrorMsg(detail);
      appToast.update(tid, { type: 'error', title: 'Cloudflared Install Failed', message: detail, duration: 9000 });
      api.get('/api/tunnel/status', { silentToast: true }).then((r) => setTunnel(r.data)).catch(() => {});
    } finally {
      setTunnelBusy('');
    }
  };

  const handleQuickTunnel = async () => {
    setTunnelBusy('quick');
    setStatusMsg('');
    setErrorMsg('');
    const tid = appToast.progress(
      null,
      'Starting Cloudflare Quick Tunnel...',
      'Registering trycloudflare.com HTTPS endpoint (HTTP/2)...',
      35
    );
    try {
      const res = await api.post('/api/tunnel/quick-start', {}, { silentToast: true, timeout: 45000 });
      setTunnel(res.data);
      if (res.data?.active_url) setTunnelHost(res.data.active_url);
      if (res.data?.active_url) {
        const msg = `Instant Internet URL live: ${res.data.active_url} (Copy & paste into Guard/Member apps!)`;
        setStatusMsg(msg);
        appToast.update(tid, { type: 'success', title: 'Internet Tunnel Connected', message: msg, progress: 100 });
      } else {
        const warnMsg = res.data?.last_error || 'Quick tunnel failed to return an active URL. Check recent logs below.';
        setErrorMsg(warnMsg);
        appToast.update(tid, { type: 'error', title: 'Cloudflare Tunnel Failed', message: warnMsg, duration: 9000 });
      }
    } catch (err) {
      const detail = err.response?.data?.detail || err.message || 'Quick tunnel failed to start.';
      setErrorMsg(detail);
      appToast.update(tid, { type: 'error', title: 'Cloudflare Tunnel Failed', message: detail, duration: 9500 });
      api.get('/api/tunnel/status', { silentToast: true }).then((r) => setTunnel(r.data)).catch(() => {});
    } finally {
      setTunnelBusy('');
    }
  };

  const saveTunnelConfig = async (enabledOverride) => {
    setStatusMsg('');
    setErrorMsg('');
    try {
      const payload = {
        public_hostname: tunnelHost,
        ...(tunnelToken.trim() ? { tunnel_token: tunnelToken.trim() } : {}),
        ...(typeof enabledOverride === 'boolean' ? { enabled: enabledOverride } : {}),
      };
      const res = await api.put('/api/tunnel/config', payload);
      setTunnel(res.data);
      setTunnelToken('');
      setStatusMsg(
        typeof enabledOverride === 'boolean'
          ? enabledOverride
            ? 'Cloudflare Tunnel started securely.'
            : 'Cloudflare Tunnel stopped.'
          : 'Cloudflare Tunnel configuration saved.'
      );
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Cloudflare Tunnel update failed.');
    }
  };

  const updatePassword = async (e) => {
    e.preventDefault();
    setStatusMsg('');
    setErrorMsg('');
    try {
      await api.post('/api/auth/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setStatusMsg('Admin password updated successfully.');
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Password update failed.');
    }
  };

  const handleAdminResetUserPassword = async (e) => {
    e.preventDefault();
    if (!resetUserId || resetUserPass.length < 6) return;
    setStatusMsg('');
    setErrorMsg('');
    try {
      const res = await api.post('/api/auth/admin-reset-password', {
        user_id: Number(resetUserId),
        new_password: resetUserPass,
      });
      setResetUserPass('');
      setStatusMsg(res.data?.message || 'User password reset cleanly.');
      await loadAll();
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to reset user password.');
    }
  };

  const handleRestartNow = async () => {
    setRestartingNow(true);
    setStatusMsg('');
    setErrorMsg('');
    try {
      await api.post('/api/system/restart');
      setStatusMsg('Fresh restart triggered — clearing browser caches & cookies and reloading...');
      await clearBrowserCachesAndCookies();
      const deadline = Date.now() + 20000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 900));
        try {
          const h = await api.get('/health', { timeout: 2000 });
          if (h?.data?.status === 'ok') break;
        } catch {
          // waiting for fresh server process
        }
      }
      window.location.reload();
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'Failed to restart service.');
      setRestartingNow(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-white">Edge Server Health &amp; Settings</h2>
        <p className="text-xs text-slate-400">
          Monitor local hardware telemetry, Dual USB + HTTP relay settings, Cloudflare Tunnel, and point-to-point diagnostic trace logs
        </p>
      </div>

      {statusMsg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-200">
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Master Service Control (1-Click Pause / Resume for Demo, Billing Lock, or Co-Existence) */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Power
              className={`h-4 w-4 ${
                serviceStatus?.service_enabled !== false ? 'text-emerald-400' : 'text-amber-400'
              }`}
            />
            Master EdgeGate Service:{' '}
            <span
              className={
                serviceStatus?.service_enabled !== false ? 'text-emerald-300' : 'text-amber-300'
              }
            >
              {serviceStatus?.service_enabled !== false ? 'ACTIVE' : 'PAUSED / SUSPENDED'}
            </span>
          </div>
          <p className="text-xs text-slate-400">
            Pause in 1 click after a demo, for unpaid accounts, or to avoid clashing with another ANPR setup—without uninstalling.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={pauseReason}
            onChange={(e) => setPauseReason(e.target.value)}
            placeholder="Pause reason (e.g. Demo / Unpaid / Standby)"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white w-64"
          />
          {serviceStatus?.service_enabled !== false ? (
            <button
              type="button"
              onClick={() => onToggleService && onToggleService(false, pauseReason)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/50 bg-amber-500/15 hover:bg-amber-500/25 px-3.5 py-2 text-xs font-semibold text-amber-200"
            >
              <PauseCircle className="h-4 w-4" />
              Pause Service
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onToggleService && onToggleService(true, '')}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3.5 py-2 text-xs font-semibold text-slate-950"
            >
              <PlayCircle className="h-4 w-4" />
              Resume Service
            </button>
          )}
        </div>
      </div>

      {/* Health Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Cpu className="h-4 w-4 text-emerald-400" />
            CPU Usage
          </div>
          <div className="text-2xl font-bold text-white mt-1">
            {health ? `${health.cpu_percent}%` : '—'}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <HardDrive className="h-4 w-4 text-sky-400" />
            RAM Usage
          </div>
          <div className="text-2xl font-bold text-white mt-1">
            {health ? `${health.memory_percent}%` : '—'}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Database className="h-4 w-4 text-emerald-400" />
            SQLite WAL &amp; Port
          </div>
          <div className="text-lg font-bold text-emerald-300 mt-1">
            {health?.wal_active ? 'WAL ACTIVE' : 'CHECK DB'} · :{netInfo?.port || health?.port || 18472}
          </div>
          {netInfo?.local_url && (
            <div className="text-[11px] font-mono text-slate-400 mt-0.5 truncate">
              LAN: {netInfo.local_url}
            </div>
          )}
        </div>
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Wifi className="h-4 w-4 text-emerald-400" />
            Realtime Stream
          </div>
          <div className="text-lg font-bold text-white mt-1">
            {wsConnected ? 'WS Connected' : 'Reconnecting'} · {health?.ocr_ready ? 'AI Ready' : 'AI Loading'}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <form
          onSubmit={saveSettings}
          className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4"
        >
          <h3 className="text-sm font-semibold text-white flex items-center gap-2">
            <Activity className="h-4 w-4 text-emerald-400" />
            Barrier (USB + HTTP) &amp; Offline Alert Configuration
          </h3>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-slate-300 mb-1">Default Barrier Driver</label>
              <select
                value={settings.barrier_mode}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    barrier_mode: e.target.value,
                    simulation_mode: e.target.value === 'MOCK',
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                <option value="NONE">NONE (Monitor Only — No Barrier)</option>
                <option value="MOCK">MOCK (Simulation)</option>
                <option value="USB_AND_HTTP">USB_AND_HTTP (Both USB + HTTP)</option>
                <option value="HTTP_RELAY">HTTP_RELAY (ESP32 / Shelly)</option>
                <option value="USB_RELAY">USB_RELAY (Serial)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">Default Cooldown (s)</label>
              <input
                type="number"
                min={1}
                max={300}
                value={settings.default_cooldown_seconds}
                onChange={(e) =>
                  setSettings({ ...settings, default_cooldown_seconds: e.target.value })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-slate-950/70 p-3">
            <div>
              <label className="block text-xs text-slate-300 mb-1">
                Auto-Open Gate Accuracy (0–100%)
              </label>
              <input
                type="number"
                min={0}
                max={100}
                value={Math.round(Number(settings.auto_open_threshold ?? 0.5) * 100)}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    auto_open_threshold: Math.max(0.0, Math.min(1.0, (Number(e.target.value) || 0) / 100)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              />
              <p className="text-[10px] text-emerald-300 mt-1">
                Set e.g. 10%, 50%, or 80%: &ge; threshold auto-opens barrier
              </p>
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">
                Guard Confirmation Min (%)
              </label>
              <input
                type="number"
                min={0}
                max={95}
                value={Math.round(Number(settings.guard_confirm_threshold ?? 0.0) * 100)}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    guard_confirm_threshold: Math.max(0.0, Math.min(0.95, (Number(e.target.value) || 0) / 100)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              />
              <p className="text-[10px] text-amber-300 mt-1">
                Below auto-open holds or alerts guard
              </p>
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">
                Barrier Hold-Open Duration (Seconds)
              </label>
              <input
                type="number"
                min={1}
                max={120}
                step={0.5}
                value={settings.barrier_hold_seconds ?? 6}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    barrier_hold_seconds: Math.max(1, Math.min(120, Number(e.target.value) || 6)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              />
              <p className="text-[10px] text-sky-300 mt-1">
                Relay pulse / gate open duration (1–120s)
              </p>
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">
                When Accuracy &lt; Auto-Open Cutoff
              </label>
              <select
                value={settings.low_accuracy_action || 'WAIT_GUARD_REMOTE'}
                onChange={(e) =>
                  setSettings({ ...settings, low_accuracy_action: e.target.value })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white"
              >
                <option value="WAIT_GUARD_REMOTE">Wait for Guard / Remote (Never block remote)</option>
                <option value="AUTO_OPEN">Auto-Open Gate Even Below Cutoff</option>
              </select>
              <p className="text-[10px] text-slate-400 mt-1">
                Physical IR remote &amp; guard manual button always remain active
              </p>
            </div>
            <div className="col-span-2 pt-1 space-y-2">
              <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={settings.reverse_logging_enabled !== false}
                  onChange={(e) =>
                    setSettings({ ...settings, reverse_logging_enabled: e.target.checked })
                  }
                />
                Enable Reverse Logging (Capture 3-angle images &amp; log Unverified on Manual / IR Remote open)
              </label>
              <label className="inline-flex items-center gap-2 text-xs text-emerald-200 cursor-pointer block">
                <input
                  type="checkbox"
                  checked={settings.vehicle_only_mode !== false}
                  onChange={(e) =>
                    setSettings({ ...settings, vehicle_only_mode: e.target.checked })
                  }
                />
                Vehicle-Only Priority Mode (Ignore pedestrians/shadows &amp; skip saving empty human triggers)
              </label>
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">
                Auto-Delete Retention Days (Default 30)
              </label>
              <input
                type="number"
                min={1}
                max={365}
                value={settings.retention_days ?? 30}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    retention_days: Math.max(1, Math.min(365, Number(e.target.value) || 30)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs text-slate-300 mb-1">
              Camera Health Check Interval (minutes, default 15)
            </label>
            <input
              type="number"
              min={1}
              max={120}
              value={settings.camera_check_interval_minutes ?? 15}
              onChange={(e) =>
                setSettings({ ...settings, camera_check_interval_minutes: e.target.value })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            />
          </div>

          <div className="rounded-xl border border-sky-500/35 bg-sky-950/20 p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <label className="block text-xs font-semibold text-sky-200">
                  Scheduled Fresh Restart &amp; Cache Clear (Default: Every 1 Hr)
                </label>
                <p className="text-[10px] text-slate-400">
                  Clears backend RAM/caches, camera buffers, and browser cache/cookies (hard refresh) so 24x7 operation never hangs.
                </p>
              </div>
              <button
                type="button"
                disabled={restartingNow}
                onClick={handleRestartNow}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/50 bg-sky-500/20 hover:bg-sky-500/30 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-sky-200"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${restartingNow ? 'animate-spin' : ''}`} />
                {restartingNow ? 'Restarting...' : 'Restart & Clear Cache Now'}
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 items-center">
              <select
                value={Number(settings.auto_restart_hours ?? 1)}
                onChange={(e) =>
                  setSettings({ ...settings, auto_restart_hours: Number(e.target.value) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                <option value={1}>Every 1 Hour (Default - Recommended)</option>
                <option value={3}>Every 3 Hours</option>
                <option value={6}>Every 6 Hours</option>
                <option value={9}>Every 9 Hours</option>
                <option value={12}>Every 12 Hours</option>
                <option value={0}>Disabled (Manual Restart Only)</option>
              </select>
              <div className="text-[11px] font-mono text-slate-300">
                {netInfo?.maintenance?.next_restart_at
                  ? `Next Restart: ${formatDateTime(netInfo.maintenance.next_restart_at)}`
                  : 'Next Restart: On Schedule'}
              </div>
            </div>
          </div>

          <div>
            <label className="block text-xs text-slate-300 mb-1">
              Global HTTP Relay URLs (comma-separated for 2+ HTTP relays)
            </label>
            <input
              type="text"
              value={settings.http_relay_url}
              onChange={(e) => setSettings({ ...settings, http_relay_url: e.target.value })}
              placeholder="http://192.168.1.241:1880/relay/edgegate?turn=on, http://192.168.1.242:1880/open"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
            />
          </div>

          <div>
            <div className="flex items-center justify-between gap-2 mb-1">
              <label className="block text-xs text-slate-300">
                Global USB Relay Serial Port (Auto-Detected from PC)
              </label>
              <button
                type="button"
                onClick={loadAll}
                className="rounded border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 text-[10px] font-semibold text-sky-200 hover:bg-sky-500/25"
              >
                Re-Scan USB
              </button>
            </div>
            <input
              type="text"
              value={settings.usb_relay_port}
              onChange={(e) => setSettings({ ...settings, usb_relay_port: e.target.value })}
              placeholder={
                availablePorts.length > 0
                  ? `Detected: ${availablePorts[0].device}`
                  : 'Leave blank if no USB Relay (Monitor Only / Network API)'
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
            />
            {availablePorts.length > 0 ? (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {availablePorts.map((p) => (
                  <button
                    key={p.device}
                    type="button"
                    onClick={() => setSettings({ ...settings, usb_relay_port: p.device })}
                    className="rounded border border-emerald-500/40 bg-emerald-500/10 hover:bg-emerald-500/20 px-2 py-0.5 text-[10px] font-mono text-emerald-200"
                  >
                    Use {p.device} {p.description ? `(${p.description})` : ''}
                  </button>
                ))}
              </div>
            ) : (
              <p className="mt-1 text-[10px] text-slate-400">
                No USB Relay detected on this PC — COM port is NOT needed for Monitor-Only or Network API mode.
              </p>
            )}
          </div>

          <div className="pt-2 border-t border-slate-800 space-y-3">
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-300 flex items-center gap-1.5 font-medium">
                <Bell className="h-3.5 w-3.5 text-amber-400" />
                Optional Internet Webhook (Auto-Queued Offline)
              </span>
              <span className="text-slate-400">
                Queue: {queueStats.pending} pending · {queueStats.sent} sent
              </span>
            </div>
            <input
              type="text"
              value={settings.webhook_url}
              onChange={(e) => setSettings({ ...settings, webhook_url: e.target.value })}
              placeholder="https://hooks.yourdomain.com/gate-alert (optional)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
            />
          </div>

          <button
            type="submit"
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950"
          >
            <Save className="h-3.5 w-3.5" />
            Save Edge Settings
          </button>
        </form>

        <div className="space-y-6">
          {/* Cloudflare Tunnel Card */}
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Globe className="h-4 w-4 text-sky-400" />
                Internet Access Anywhere (Guard &amp; Member Apps)
              </h3>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  tunnel?.running
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : 'bg-slate-800 text-slate-400'
                }`}
              >
                {tunnel?.running ? 'CONNECTED' : tunnel?.installed ? 'STOPPED' : 'NOT INSTALLED'}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
              Access Web Console, Guard App &amp; Member App from 4G/5G Mobile Data anywhere without router port-forwarding.
            </p>

            {!tunnel?.installed && (
              <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-amber-200">
                  Cloudflare Tunnel binary is not installed on this server yet.
                </span>
                <button
                  type="button"
                  disabled={tunnelBusy !== ''}
                  onClick={handleInstallCloudflared}
                  className="rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-50 px-3 py-1.5 text-xs font-bold text-slate-950"
                >
                  {tunnelBusy === 'install' ? 'Downloading...' : '1-Click Auto-Install Tunnel'}
                </button>
              </div>
            )}

            {(tunnel?.quick_url || tunnel?.active_url) && (
              <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-[10px] uppercase tracking-wider text-emerald-300 font-bold">
                    Public Internet URL (Use in Guard &amp; Member Apps Anywhere)
                  </div>
                  <div className="text-xs font-mono text-white truncate">
                    {tunnel.quick_url || tunnel.active_url}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    const url = tunnel.quick_url || tunnel.active_url;
                    try {
                      await navigator.clipboard.writeText(url);
                      setStatusMsg(`Copied Remote HTTPS URL: ${url}`);
                    } catch {
                      setStatusMsg(`Remote HTTPS URL: ${url}`);
                    }
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/50 bg-emerald-500/20 px-2.5 py-1 text-xs font-semibold text-emerald-200"
                >
                  <Copy className="h-3.5 w-3.5" />
                  Copy URL
                </button>
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={!tunnel?.installed || tunnelBusy !== ''}
                onClick={handleQuickTunnel}
                className="rounded-lg border border-emerald-500/50 bg-emerald-500/15 hover:bg-emerald-500/25 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-emerald-200"
              >
                {tunnelBusy === 'quick' ? 'Starting Quick URL...' : 'Start Instant Internet URL (Zero Config)'}
              </button>
              {tunnel?.running && (
                <button
                  type="button"
                  onClick={() => saveTunnelConfig(false)}
                  className="rounded-lg bg-rose-500/20 text-rose-200 border border-rose-500/40 px-3 py-1.5 text-xs font-semibold"
                >
                  Stop Internet Tunnel
                </button>
              )}
            </div>

            <div className="pt-2 border-t border-slate-800 space-y-2.5">
              <div className="text-[11px] font-semibold text-slate-300">
                Or Permanent Custom Domain (Recommended for Fixed Gate URL)
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Public HTTPS Hostname (for reference / Android)</label>
                <input
                  type="text"
                  value={tunnelHost}
                  onChange={(e) => setTunnelHost(e.target.value)}
                  placeholder="https://gate.yourdomain.com"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">
                  Tunnel Token {tunnel?.has_token ? `(Saved: ${tunnel.masked_token})` : '(from Cloudflare Zero Trust)'}
                </label>
                <input
                  type="password"
                  value={tunnelToken}
                  onChange={(e) => setTunnelToken(e.target.value)}
                  placeholder={tunnel?.has_token ? 'Leave blank to keep saved token' : 'Paste Cloudflare tunnel token'}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                />
              </div>
              {tunnel?.last_error && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-[11px] text-rose-200 space-y-1">
                  <div className="font-semibold">Tunnel Error: {tunnel.last_error}</div>
                  {Array.isArray(tunnel.recent_logs) && tunnel.recent_logs.length > 0 && (
                    <pre className="mt-1 max-h-24 overflow-auto rounded bg-black/40 p-1.5 text-[10px] font-mono text-rose-100/90 whitespace-pre-wrap">
                      {tunnel.recent_logs.slice(-5).join('\n')}
                    </pre>
                  )}
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => saveTunnelConfig(undefined)}
                  className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs font-medium text-white"
                >
                  Save Tunnel Config
                </button>
                <button
                  type="button"
                  onClick={() => saveTunnelConfig(!tunnel?.running)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                    tunnel?.running
                      ? 'bg-rose-500/20 text-rose-200 border border-rose-500/40'
                      : 'bg-sky-500 hover:bg-sky-400 text-slate-950'
                  }`}
                >
                  {tunnel?.running ? 'Stop Tunnel' : 'Save & Start Custom Domain'}
                </button>
              </div>
            </div>
          </div>

          <div className="space-y-6">
          <form
            onSubmit={updatePassword}
            className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4 h-fit"
          >
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-emerald-400" />
              Update Admin Password
            </h3>
            <div>
              <label className="block text-xs text-slate-300 mb-1">Current Password</label>
              <input
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">New Password (min 6 chars)</label>
              <input
                type="password"
                required
                minLength={6}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-4 py-2 text-xs font-semibold text-white"
            >
              Update Password
            </button>
          </form>

          {/* Password Recovery & Admin-Authorized User Reset */}
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-sky-400" />
                Password Recovery &amp; User Reset Authorization
              </h3>
              <button
                type="button"
                onClick={loadAll}
                className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-2.5 py-1 text-[11px] text-slate-200"
              >
                Refresh
              </button>
            </div>
            <p className="text-[11px] text-slate-400">
              View 6-digit OTPs requested by Guards/Members or reset any user&apos;s password directly. (If an Admin forgets their password, read <code className="text-sky-300">password_reset_otp.txt</code> inside Gate PC data folder or Webhook.)
            </p>

            {recoveryData.active_otp_requests?.filter((r) => r.otp).length > 0 && (
              <div className="rounded-xl border border-sky-500/40 bg-sky-500/10 p-3 space-y-1.5">
                <div className="text-[11px] font-bold text-sky-300 uppercase">
                  Pending Guard / Member OTP Requests (Valid 10 min)
                </div>
                {recoveryData.active_otp_requests
                  .filter((r) => r.otp)
                  .map((r) => (
                    <div key={r.id} className="flex items-center justify-between text-xs bg-slate-950/70 rounded-lg px-2.5 py-1.5">
                      <div>
                        <span className="font-semibold text-white">{r.username}</span>{' '}
                        <span className="text-slate-400">({r.role})</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-emerald-300 tracking-widest">{r.otp}</span>
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await navigator.clipboard.writeText(r.otp);
                              appToast.success('Copied OTP', `${r.username}: ${r.otp}`);
                            } catch {
                              appToast.info('OTP Ready', `${r.username}: ${r.otp}`);
                            }
                          }}
                          className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-200"
                        >
                          Copy
                        </button>
                      </div>
                    </div>
                  ))}
              </div>
            )}

            {recoveryData.users?.length > 0 && (
              <form onSubmit={handleAdminResetUserPassword} className="space-y-2.5 pt-1">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <select
                    value={resetUserId}
                    onChange={(e) => setResetUserId(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                  >
                    {recoveryData.users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.username} ({u.role}{u.flat_number ? ` · Flat ${u.flat_number}` : ''})
                      </option>
                    ))}
                  </select>
                  <input
                    type="password"
                    required
                    minLength={6}
                    value={resetUserPass}
                    onChange={(e) => setResetUserPass(e.target.value)}
                    placeholder="New Password (min 6 chars)"
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                  />
                </div>
                <button
                  type="submit"
                  className="rounded-lg bg-sky-500 hover:bg-sky-400 px-3.5 py-1.5 text-xs font-semibold text-slate-950"
                >
                  Authorize &amp; Reset User Password
                </button>
              </form>
            )}
          </div>
          </div>
        </div>
      </div>

      {/* Rolling FIFO Retention + Hardware-Locked AMC License */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white flex items-center gap-2">
            <Database className="h-4 w-4 text-emerald-400" />
            {retention?.retention_days || settings.retention_days || 30}-Day Rolling Loop Storage (FIFO Auto-Cleanup)
          </h3>
          <p className="text-xs text-slate-400">
            EdgeGate keeps {retention?.retention_days || settings.retention_days || 30} days of scan logs &amp; photos (configurable above), then automatically deletes oldest records first-in-first-out to save disk space.
          </p>
          {retention && (
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                <div className="text-slate-400">Snapshot Files</div>
                <div className="font-bold text-white">{retention.snapshot_file_count} files</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                <div className="text-slate-400">Local Media Size</div>
                <div className="font-bold text-white">{retention.snapshot_storage_mb} MB</div>
              </div>
            </div>
          )}
          <button
            type="button"
            onClick={async () => {
              const res = await api.post('/api/system/retention/purge');
              setStatusMsg(`FIFO cleanup complete: purged ${res.data.deleted_scans} expired scans (${res.data.deleted_files || 0} files).`);
              await loadAll();
            }}
            className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs font-medium text-white"
          >
            Run Storage Cleanup Now
          </button>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
            Hardware-Locked AMC &amp; IP License
          </h3>
          {licenseInfo && (
            <div className="space-y-1.5 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-400">Software Version (Desktop / Web):</span>
                <span className="font-mono font-semibold text-white">
                  Edge v{health?.version || WEB_VERSION} · Web v{WEB_VERSION} ({health?.build_date || BUILD_DATE})
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Machine ID (Hardware Bound):</span>
                <span className="font-mono font-bold text-emerald-300">{licenseInfo.machine_id}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Subscription / AMC Status:</span>
                <span className={licenseInfo.valid ? 'text-emerald-300 font-bold' : 'text-rose-300 font-bold'}>
                  {licenseInfo.status} (Valid until {String(licenseInfo.amc_valid_until || '-').slice(0, 10)})
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Subscriber / Client:</span>
                <span className="text-slate-200 font-medium">{licenseInfo.client_name || 'Evaluation'}</span>
              </div>
              <p className="text-[11px] text-slate-400">{licenseInfo.message}</p>
              <button
                type="button"
                onClick={async () => {
                  const info = `EdgeGate ANPR | Edge v${health?.version || WEB_VERSION} | Web v${WEB_VERSION} | Build ${health?.build_date || BUILD_DATE} | Machine ID: ${licenseInfo.machine_id} | Subscription: ${licenseInfo.status} (until ${String(licenseInfo.amc_valid_until || '-').slice(0, 10)})`;
                  try {
                    await navigator.clipboard.writeText(info);
                    setStatusMsg('Copied Version & Subscription details for support ticket.');
                  } catch {
                    setStatusMsg(info);
                  }
                }}
                className="mt-1 inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-2.5 py-1 text-[11px] text-slate-200"
              >
                <Copy className="h-3 w-3" />
                Copy Support Version &amp; Subscription ID
              </button>
            </div>
          )}
          <div className="flex gap-2">
            <input
              type="text"
              value={licenseKeyInput}
              onChange={(e) => setLicenseKeyInput(e.target.value)}
              placeholder="Paste signed AMC license key..."
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-mono text-white"
            />
            <button
              type="button"
              onClick={async () => {
                setStatusMsg('');
                setErrorMsg('');
                try {
                  const res = await api.post('/api/system/license/activate', {
                    license_key: licenseKeyInput,
                  });
                  setLicenseInfo(res.data);
                  setLicenseKeyInput('');
                  setStatusMsg('Hardware-locked AMC license activated!');
                } catch (err) {
                  setErrorMsg(err.response?.data?.detail || 'Invalid license key.');
                }
              }}
              className="rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-slate-950"
            >
              Activate
            </button>
          </div>
        </div>
      </div>

      {/* Standalone Point-to-Point Developer Trace Log */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <FileText className="h-4 w-4 text-emerald-400" />
              Point-to-Point Diagnostic Trace Log (Copy-Paste Ready)
            </h3>
            <p className="text-[11px] font-mono text-slate-400 mt-0.5">
              File: {traceLogs.log_file || 'logs/edgegate_trace.log'} ({traceLogs.size_bytes || 0} bytes)
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={refreshTraceLogs}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs text-white"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
            <button
              type="button"
              onClick={copyTraceLogs}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs text-white"
            >
              <Copy className="h-3.5 w-3.5" />
              Copy All
            </button>
            <button
              type="button"
              onClick={() => downloadAuthenticatedFile('/api/logs/trace/download', 'edgegate_trace.log')}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-slate-950"
            >
              <Download className="h-3.5 w-3.5" />
              Download .log
            </button>
          </div>
        </div>
        <pre className="rounded-xl border border-slate-800 bg-slate-950 p-3 text-[11px] font-mono text-slate-300 max-h-72 overflow-auto whitespace-pre-wrap">
          {(traceLogs.lines || []).length > 0
            ? traceLogs.lines.join('\n')
            : 'No trace entries yet. Trigger a scan or barrier action to see millisecond point-to-point logs.'}
        </pre>
      </div>
    </div>
  );
}
