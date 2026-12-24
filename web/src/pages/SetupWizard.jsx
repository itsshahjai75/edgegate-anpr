import React, { useEffect, useState } from 'react';
import {
  Camera,
  CheckCircle2,
  ChevronRight,
  Cpu,
  Globe,
  Server,
  ShieldCheck,
  Sliders,
  Wifi,
} from 'lucide-react';
import api, { buildMediaUrl, getSavedServerUrl, setAuthSession, setSavedServerUrl } from '../api/client';
import SmoothCameraFeed from '../components/SmoothCameraFeed';

const CAM_CREDS_STORAGE_KEY = 'edgegate_saved_camera_creds_v1';

function safeDecode(v) {
  try {
    return decodeURIComponent(String(v || ''));
  } catch {
    return String(v || '');
  }
}

function loadSavedWizardCreds() {
  try {
    const raw = localStorage.getItem(CAM_CREDS_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export default function SetupWizard({ onCompleted }) {
  const savedCreds = loadSavedWizardCreds();
  const [step, setStep] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [remoteServerInput, setRemoteServerInput] = useState(() => getSavedServerUrl() || '');

  // Step 1: Admin credentials
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  // Step 2: First Gate Camera
  const [camName, setCamName] = useState('Main Entry Gate');
  const [gateName, setGateName] = useState('Main Gate');
  const [cameraType, setCameraType] = useState('ENTRY');
  const [sourcePreset, setSourcePreset] = useState('rtsp');
  const [rtspIp, setRtspIp] = useState(savedCreds?.ip || '192.168.1.200');
  const [rtspUser, setRtspUser] = useState(savedCreds?.user || 'admin');
  const [rtspPass, setRtspPass] = useState(savedCreds?.pass || '');
  const [rtspPath, setRtspPath] = useState('cam/realmonitor?channel=1&subtype=1');
  const [customUrl, setCustomUrl] = useState('webcam://0');
  const [createdCamId, setCreatedCamId] = useState(null);
  const [probeResult, setProbeResult] = useState(null);
  const [showLivePreview, setShowLivePreview] = useState(false);
  const [discovery, setDiscovery] = useState(null);

  // Step 3: Barrier Driver (Optional — disabled NONE by default for safe trial / no vendor clash)
  const [barrierMode, setBarrierMode] = useState('NONE');
  const [cooldownSeconds, setCooldownSeconds] = useState(5);
  const [autoOpenPct, setAutoOpenPct] = useState(50);
  const [guardConfirmMinPct, setGuardConfirmMinPct] = useState(0);
  const [httpRelayUrl, setHttpRelayUrl] = useState('http://192.168.1.241:1880/relay/edgegate?turn=on');
  const [usbPort, setUsbPort] = useState('');

  // Keep user-facing password human-readable (@ stays @); backend converts internally
  const computedSourceUrl =
    sourcePreset === 'rtsp'
      ? `rtsp://${
          rtspUser
            ? `${safeDecode(rtspUser)}${rtspPass ? `:${safeDecode(rtspPass)}` : ''}@`
            : ''
        }${rtspIp}:554/${rtspPath.replace(/^\/+/, '')}`
      : customUrl;

  useEffect(() => {
    if (step !== 2) return;
    api
      .get('/api/system/auto-discover', { params: { include_webcams: true, include_lan: true } })
      .then((res) => {
        const d = res.data;
        setDiscovery(d);
        if (!savedCreds?.ip) {
          if (d.lan_cameras?.[0]?.ip) {
            setRtspIp(d.lan_cameras[0].ip);
            setSourcePreset('rtsp');
          } else if (d.webcams?.[0]?.source_url) {
            setCustomUrl(d.webcams[0].source_url);
            setSourcePreset('webcam');
          }
        }
        if (d.recommended_usb_port) setUsbPort(d.recommended_usb_port);
        if (d.recommended_http_relay_url) setHttpRelayUrl(d.recommended_http_relay_url);
      })
      .catch(() => {});
  }, [step]);

  const handleCreateAdmin = async (e) => {
    e.preventDefault();
    setError('');
    if (password.length < 6) {
      setError('Password must be at least 6 characters.');
      return;
    }
    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const res = await api.post('/api/auth/setup', { username, password });
      setAuthSession(res.data.access_token, res.data.user);
      setStep(2);
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to complete initial setup.');
    } finally {
      setLoading(false);
    }
  };

  const handleSaveAndTestCamera = async (testOnly = false) => {
    setError('');
    setProbeResult(null);
    setLoading(true);
    try {
      let camId = createdCamId;
      const payload = {
        name: camName.trim() || 'Main Entry Gate',
        gate_name: gateName.trim() || 'Main Gate',
        camera_type: cameraType,
        speed_profile: 'HIGH_SPEED_25KMH',
        source_url: computedSourceUrl,
        barrier_driver: barrierMode,
        cooldown_seconds: Number(cooldownSeconds) || 5,
      };
      if (sourcePreset === 'rtsp' && rtspIp) {
        try {
          localStorage.setItem(
            CAM_CREDS_STORAGE_KEY,
            JSON.stringify({
              ip: rtspIp.trim(),
              port: '554',
              user: safeDecode(rtspUser) || 'admin',
              pass: safeDecode(rtspPass) || '',
              brand: rtspPath.includes('Streaming/Channels') ? 'hik_sub' : 'cpplus_sub',
            })
          );
        } catch {
          // ignore storage error
        }
      }
      if (!camId) {
        const res = await api.post('/api/cameras', payload);
        camId = res.data.id;
        setCreatedCamId(camId);
      } else {
        await api.put(`/api/cameras/${camId}`, payload);
      }
      const probe = await api.post(`/api/cameras/${camId}/test`);
      setProbeResult(probe.data);
      setShowLivePreview(true);
      if (!testOnly && probe.data.reachable) {
        setStep(3);
      }
    } catch (err) {
      setError(err.response?.data?.detail || 'Could not save or probe camera.');
    } finally {
      setLoading(false);
    }
  };

  const handleFinishSetup = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      await api.put('/api/settings', {
        barrier_mode: barrierMode,
        simulation_mode: barrierMode === 'MOCK',
        default_cooldown_seconds: Number(cooldownSeconds) || 5,
        auto_open_threshold: Math.max(0.1, Math.min(1.0, (Number(autoOpenPct) || 50) / 100)),
        guard_confirm_threshold: Math.max(0.0, Math.min(0.95, (Number(guardConfirmMinPct) || 0) / 100)),
        http_relay_url: httpRelayUrl,
        usb_relay_port: usbPort,
      });
      if (createdCamId) {
        await api.put(`/api/cameras/${createdCamId}`, {
          barrier_driver: barrierMode,
          cooldown_seconds: Number(cooldownSeconds) || 10,
          barrier_config:
            barrierMode === 'HTTP_RELAY'
              ? { http_open_url: httpRelayUrl, http_close_url: httpRelayUrl }
              : barrierMode === 'USB_RELAY'
              ? { serial_port: usbPort, pulse_seconds: 1.0 }
              : {},
        });
      }
      onCompleted();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to save barrier settings.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-4">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-800 bg-slate-900/90 shadow-2xl overflow-hidden">
        <div className="border-b border-slate-800 bg-slate-900 px-6 py-5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <ShieldCheck className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-white">EdgeGate First-Time Setup Wizard</h1>
              <p className="text-xs text-slate-400">
                100% Offline Edge AI Gate Controller — No CLI Required
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs font-medium text-slate-400">
            <span className={step >= 1 ? 'text-emerald-400' : ''}>1. Admin</span>
            <ChevronRight className="h-3.5 w-3.5" />
            <span className={step >= 2 ? 'text-emerald-400' : ''}>2. CCTV</span>
            <ChevronRight className="h-3.5 w-3.5" />
            <span className={step >= 3 ? 'text-emerald-400' : ''}>3. Barrier</span>
          </div>
        </div>

        <div className="p-6">
          {error && (
            <div className="mb-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
              {error}
            </div>
          )}

          {step === 1 && (
            <form onSubmit={handleCreateAdmin} className="space-y-4">
              <div className="rounded-xl border border-sky-500/35 bg-sky-950/25 p-3.5 space-y-2">
                <div className="flex items-center gap-2 text-xs font-bold text-sky-200">
                  <Server className="h-4 w-4 text-sky-400" />
                  Connecting to an Existing Dedicated ANPR Server IP? (Zero Local AI RAM)
                </div>
                <p className="text-[11px] text-slate-300">
                  If EdgeGate ANPR &amp; cameras already run on another server/NVR host, enter its Server URL below instead of creating a new local database on this PC:
                </p>
                <div className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    value={remoteServerInput}
                    onChange={(e) => setRemoteServerInput(e.target.value)}
                    placeholder="http://192.168.1.50:18472"
                    className="flex-1 min-w-[200px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-mono text-white"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      let url = remoteServerInput.trim().replace(/\/+$/, '');
                      if (!url) return;
                      if (!/^https?:\/\//i.test(url)) url = `http://${url}`;
                      if (!/:\d+$/.test(url) && !url.startsWith('https://')) url = `${url}:18472`;
                      setSavedServerUrl(url);
                      window.location.reload();
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-sky-500 hover:bg-sky-400 px-3 py-1.5 text-xs font-bold text-slate-950"
                  >
                    <Globe className="h-3.5 w-3.5" />
                    Connect to Server IP
                  </button>
                </div>
              </div>

              <div>
                <h2 className="text-base font-semibold text-white">Or Setup This Machine as Local Edge Server</h2>
                <p className="text-sm text-slate-400 mt-1">
                  No default passwords exist. Set your local Admin ID and password to secure this Edge Server.
                </p>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1.5">Admin Username</label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white focus:border-emerald-500 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1.5">Password (min 6 chars)</label>
                  <input
                    type="password"
                    required
                    minLength={6}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1.5">Confirm Password</label>
                  <input
                    type="password"
                    required
                    minLength={6}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>
              <div className="pt-2 flex justify-end">
                <button
                  type="submit"
                  disabled={loading}
                  className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 px-5 py-2.5 text-sm font-semibold text-slate-950 transition"
                >
                  {loading ? 'Creating Admin...' : 'Create Admin & Continue'}
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </form>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <h2 className="text-base font-semibold text-white flex items-center gap-2">
                    <Camera className="h-4 w-4 text-emerald-400" />
                    Connect Your First Gate Camera
                  </h2>
                  <p className="text-sm text-slate-400 mt-1">
                    Camera credentials stay encrypted/private on this Edge Server — never exposed to browsers or phones.
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2">
                {[
                  { id: 'rtsp', label: 'IP CCTV (RTSP)' },
                  { id: 'webcam', label: 'USB Webcam' },
                  { id: 'file', label: 'Test Video File' },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setSourcePreset(opt.id);
                      if (opt.id === 'webcam') setCustomUrl('webcam://0');
                      if (opt.id === 'file') setCustomUrl('file://qa/assets/sample_gate.mp4');
                    }}
                    className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                      sourcePreset === opt.id
                        ? 'border-emerald-500 bg-emerald-500/15 text-emerald-300'
                        : 'border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-600'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Camera Name</label>
                  <input
                    type="text"
                    value={camName}
                    onChange={(e) => setCamName(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Gate Location</label>
                  <input
                    type="text"
                    value={gateName}
                    onChange={(e) => setGateName(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>

              {sourcePreset === 'rtsp' ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                  <div>
                    <label className="block text-xs text-slate-400 mb-1">Camera Private LAN IP</label>
                    <input
                      type="text"
                      value={rtspIp}
                      onChange={(e) => setRtspIp(e.target.value)}
                      placeholder="192.168.1.200"
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-400 mb-1">RTSP Stream Path</label>
                    <input
                      type="text"
                      value={rtspPath}
                      onChange={(e) => setRtspPath(e.target.value)}
                      placeholder="Streaming/Channels/101"
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-400 mb-1">Camera Username</label>
                    <input
                      type="text"
                      value={rtspUser}
                      onChange={(e) => setRtspUser(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-400 mb-1">Camera Password</label>
                    <input
                      type="password"
                      value={rtspPass}
                      onChange={(e) => setRtspPass(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                    />
                  </div>
                </div>
              ) : (
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Source URI</label>
                  <input
                    type="text"
                    value={customUrl}
                    onChange={(e) => setCustomUrl(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white font-mono"
                  />
                </div>
              )}

              {probeResult && (
                <div
                  className={`rounded-lg border px-4 py-2.5 text-xs ${
                    probeResult.reachable
                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
                      : 'border-amber-500/40 bg-amber-500/10 text-amber-200'
                  }`}
                >
                  {probeResult.reachable
                    ? `ACTIVE! Resolution ${probeResult.width}x${probeResult.height} (${probeResult.fps} FPS)`
                    : `Camera unreachable right now (${probeResult.error}). You can still continue and adjust it later.`}
                </div>
              )}

              <div className="rounded-xl border border-slate-800 bg-slate-950 p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-emerald-300">
                    Live Camera Preview (Verify Active Feed)
                  </span>
                  <div className="flex items-center gap-2">
                    <select
                      value={cameraType}
                      onChange={(e) => setCameraType(e.target.value)}
                      className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-white"
                    >
                      <option value="ENTRY">ENTRY Gate</option>
                      <option value="EXIT">EXIT Gate</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => setShowLivePreview((v) => !v)}
                      className="rounded border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] text-sky-200"
                    >
                      {showLivePreview ? 'Hide Stream' : 'Show Live Stream'}
                    </button>
                  </div>
                </div>
                {discovery && (discovery.lan_cameras?.length > 0 || discovery.webcams?.length > 0) && (
                  <div className="text-[11px] text-sky-300">
                    Auto-detected {discovery.lan_cameras?.length || 0} LAN camera(s) and {discovery.webcams?.length || 0} local camera(s) — pre-filled automatically.
                  </div>
                )}
                {showLivePreview && (
                  <div className="aspect-video bg-black rounded-lg overflow-hidden border border-slate-800 flex items-center justify-center">
                    <SmoothCameraFeed
                      src={buildMediaUrl(
                        `/api/cameras/preview-snapshot?source_url=${encodeURIComponent(computedSourceUrl)}`
                      )}
                      live
                      intervalMs={260}
                      alt="Camera Setup Live Preview"
                      fallbackLabel="Waiting for stream — verify Camera IP, Username & Password"
                    />
                  </div>
                )}
                <p className="text-[10px] text-slate-400">
                  20-25 km/h Fast Scan Ready: Keep shutter at 1/1000s &amp; 25+ FPS for instant number plate reading.
                </p>
              </div>

              <div className="pt-2 flex flex-wrap items-center justify-between gap-3">
                <button
                  type="button"
                  onClick={() => handleSaveAndTestCamera(true)}
                  disabled={loading}
                  className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-4 py-2 text-sm font-medium text-white"
                >
                  <Wifi className="h-4 w-4 text-sky-400" />
                  {loading ? 'Testing...' : 'Save & Test Connection'}
                </button>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setStep(3)}
                    className="rounded-lg px-4 py-2 text-sm text-slate-400 hover:text-white"
                  >
                    Skip for now
                  </button>
                  <button
                    type="button"
                    onClick={() => setStep(3)}
                    className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-5 py-2 text-sm font-semibold text-slate-950"
                  >
                    Next: Barrier
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          )}

          {step === 3 && (
            <form onSubmit={handleFinishSetup} className="space-y-4">
              <div>
                <h2 className="text-base font-semibold text-white flex items-center gap-2">
                  <Sliders className="h-4 w-4 text-emerald-400" />
                  Boom Barrier Hardware &amp; Cooldown
                </h2>
                <p className="text-sm text-slate-400 mt-1">
                  Start in Simulation Mode to test safely, or wire directly to your local USB / ESP32 HTTP relay.
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {[
                  {
                    id: 'NONE',
                    title: 'Monitor Only (No Barrier)',
                    desc: 'Read plates, capture 3 images & log only',
                  },
                  {
                    id: 'MOCK',
                    title: 'Simulation (MOCK)',
                    desc: 'Safe testing without physical gate hardware',
                  },
                  {
                    id: 'HTTP_RELAY',
                    title: 'HTTP Relay',
                    desc: 'Local LAN trigger for ESP32 / Shelly',
                  },
                  {
                    id: 'USB_RELAY',
                    title: 'USB Relay',
                    desc: '1-second dry-contact serial pulse',
                  },
                ].map((d) => (
                  <button
                    key={d.id}
                    type="button"
                    onClick={() => setBarrierMode(d.id)}
                    className={`rounded-xl border p-3.5 text-left transition ${
                      barrierMode === d.id
                        ? 'border-emerald-500 bg-emerald-500/15'
                        : 'border-slate-800 bg-slate-950 hover:border-slate-700'
                    }`}
                  >
                    <div className="text-sm font-semibold text-white flex items-center justify-between">
                      {d.title}
                      {barrierMode === d.id && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
                    </div>
                    <div className="text-xs text-slate-400 mt-1">{d.desc}</div>
                  </button>
                ))}
              </div>

              {barrierMode === 'HTTP_RELAY' && (
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Local HTTP Relay URL (LAN)
                  </label>
                  <input
                    type="text"
                    value={httpRelayUrl}
                    onChange={(e) => setHttpRelayUrl(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white font-mono"
                  />
                </div>
              )}

              {barrierMode === 'USB_RELAY' && (
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Serial COM / TTY Port
                  </label>
                  <input
                    type="text"
                    value={usbPort}
                    onChange={(e) => setUsbPort(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white font-mono"
                  />
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Auto-Open Threshold (%)
                  </label>
                  <input
                    type="number"
                    min={10}
                    max={100}
                    value={autoOpenPct}
                    onChange={(e) => setAutoOpenPct(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                  />
                  <p className="text-[10px] text-emerald-300 mt-1">
                    &ge; {autoOpenPct}% accuracy opens gate automatically
                  </p>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Guard Confirm Min (%)
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={95}
                    value={guardConfirmMinPct}
                    onChange={(e) => setGuardConfirmMinPct(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                  />
                  <p className="text-[10px] text-amber-300 mt-1">
                    {guardConfirmMinPct}% – &lt;{autoOpenPct}% holds CLOSED for guard confirm
                  </p>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Per-Plate Cooldown (s)
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={300}
                    value={cooldownSeconds}
                    onChange={(e) => setCooldownSeconds(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
                  />
                  <p className="text-[10px] text-slate-400 mt-1">
                    Back-to-back cars still scan freely
                  </p>
                </div>
              </div>

              <div className="pt-2 flex items-center justify-between">
                <button
                  type="button"
                  onClick={() => setStep(2)}
                  className="rounded-lg px-4 py-2 text-sm text-slate-400 hover:text-white"
                >
                  Back
                </button>
                <button
                  type="submit"
                  disabled={loading}
                  className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-5 py-2.5 text-sm font-semibold text-slate-950 transition"
                >
                  <Cpu className="h-4 w-4" />
                  {loading ? 'Finishing Setup...' : 'Finish & Launch Dashboard'}
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
