import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Bot,
  Building2,
  Camera,
  Car,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  Menu,
  PauseCircle,
  PlayCircle,
  ScrollText,
  Settings,
  Shield,
  Volume2,
  VolumeX,
  Wifi,
  WifiOff,
  X,
} from 'lucide-react';
import api, {
  clearAuthSession,
  clearBrowserCachesAndCookies,
  getStoredUser,
  getToken,
} from './api/client';
import { useEventStream } from './hooks/useEventStream';
import AnalysisPage from './pages/AnalysisPage';
import AgentPage from './pages/AgentPage';
import CamerasPage from './pages/CamerasPage';
import CompaniesPage from './pages/CompaniesPage';
import DashboardPage from './pages/DashboardPage';
import LoginPage from './pages/LoginPage';
import LogsPage from './pages/LogsPage';
import SettingsPage from './pages/SettingsPage';
import SetupWizard from './pages/SetupWizard';
import TestLabPage from './pages/TestLabPage';
import VehiclesPage from './pages/VehiclesPage';
import { ToastViewport } from './components/ToastProvider';
import { WEB_VERSION } from './version';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'agent', label: 'AI Agent & MCP', icon: Bot },
  { id: 'analysis', label: 'Analysis & Reports', icon: BarChart3 },
  { id: 'vehicles', label: 'Residents & Vehicles', icon: Car },
  { id: 'companies', label: 'Company Logos', icon: Building2 },
  { id: 'cameras', label: 'Cameras & ROIs', icon: Camera },
  { id: 'testlab', label: 'Test Lab', icon: FlaskConical },
  { id: 'logs', label: 'System Logs', icon: ScrollText },
  { id: 'settings', label: 'Settings & Health', icon: Settings },
];

export default function App() {
  const [bootState, setBootState] = useState('loading'); // loading | setup | login | ready
  const [user, setUser] = useState(getStoredUser());
  const [activeTab, setActiveTab] = useState('dashboard');
  const [liveEvents, setLiveEvents] = useState([]);
  const [barrierStates, setBarrierStates] = useState({});
  const [cameraStatuses, setCameraStatuses] = useState({});
  const [serviceStatus, setServiceStatus] = useState({
    service_enabled: true,
    service_disabled_reason: '',
    status: 'ACTIVE',
  });
  const [togglingService, setTogglingService] = useState(false);
  const [toast, setToast] = useState(null);
  const [unverifiedAlert, setUnverifiedAlert] = useState(null);
  const [serverVersion, setServerVersion] = useState(WEB_VERSION);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [alarmMuted, setAlarmMuted] = useState(() => localStorage.getItem('edgegate_alarm_muted') === '1');
  const [logoutNotice, setLogoutNotice] = useState('');
  const lastActivityRef = useRef(Date.now());

  const playUnverifiedAlarm = useCallback(() => {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const notes = [
        { freq: 880, start: 0.0, dur: 0.14 },
        { freq: 660, start: 0.18, dur: 0.14 },
        { freq: 920, start: 0.36, dur: 0.22 },
      ];
      notes.forEach((n) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(n.freq, ctx.currentTime + n.start);
        gain.gain.setValueAtTime(0.18, ctx.currentTime + n.start);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + n.start + n.dur);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + n.start);
        osc.stop(ctx.currentTime + n.start + n.dur + 0.02);
      });
    } catch {
      // ignore audio autoplay restriction until first user interaction
    }
  }, []);

  const showDesktopAlert = useCallback((title, body) => {
    try {
      if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
        new Notification(title, { body });
      }
    } catch {
      // ignore if notifications unavailable
    }
  }, []);

  const toggleMute = () => {
    setAlarmMuted((prev) => {
      const next = !prev;
      localStorage.setItem('edgegate_alarm_muted', next ? '1' : '0');
      return next;
    });
    if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
      Notification.requestPermission().catch(() => {});
    }
  };

  const checkBoot = useCallback(async () => {
    try {
      const setupRes = await api.get('/api/auth/setup-status');
      if (setupRes.data.needs_setup) {
        setBootState('setup');
        return;
      }
      if (!getToken()) {
        setBootState('login');
        return;
      }
      const meRes = await api.get('/api/auth/me');
      setUser(meRes.data);
      const [svcRes, healthRes] = await Promise.all([
        api.get('/api/system/service').catch(() => null),
        api.get('/health').catch(() => null),
      ]);
      if (svcRes?.data) setServiceStatus(svcRes.data);
      if (healthRes?.data?.version) setServerVersion(healthRes.data.version);
      setBootState('ready');
    } catch {
      setBootState('login');
    }
  }, []);

  useEffect(() => {
    checkBoot();
    const onUnauth = () => {
      setUser(null);
      setBootState('login');
    };
    window.addEventListener('anpr:unauthorized', onUnauth);
    return () => window.removeEventListener('anpr:unauthorized', onUnauth);
  }, [checkBoot]);

  const handleWsEvent = useCallback((payload) => {
    if (payload.event === 'connected') {
      if (payload.service) setServiceStatus(payload.service);
      const bMap = {};
      (payload.barriers || []).forEach((b) => {
        bMap[b.camera_id] = b;
      });
      setBarrierStates((prev) => ({ ...prev, ...bMap }));
      const cMap = {};
      (payload.cameras || []).forEach((c) => {
        cMap[c.camera_id] = c;
      });
      setCameraStatuses((prev) => ({ ...prev, ...cMap }));
      return;
    }

    if (payload.event === 'service_status') {
      setServiceStatus(payload);
      window.dispatchEvent(new CustomEvent('edgegate:sync', { detail: { domain: 'service', ...payload } }));
      return;
    }

    if (payload.event === 'settings_updated' || payload.event === 'data_sync' || payload.event === 'cache_cleared') {
      window.dispatchEvent(new CustomEvent('edgegate:sync', { detail: payload }));
      return;
    }

    if (payload.event === 'system_restarting') {
      setToast({
        status: 'AUTHORIZED_PLATE',
        text: 'Scheduled Fresh Restart: clearing caches & refreshing dashboard...',
      });
      (async () => {
        await clearBrowserCachesAndCookies();
        const deadline = Date.now() + 20000;
        while (Date.now() < deadline) {
          await new Promise((r) => setTimeout(r, 900));
          try {
            const h = await api.get('/health', { timeout: 2000 });
            if (h?.data?.status === 'ok') break;
          } catch {
            // waiting for server restart
          }
        }
        window.location.reload();
      })();
      return;
    }

    if (payload.event === 'camera_health_summary') {
      const cMap = {};
      (payload.cameras || []).forEach((c) => {
        cMap[c.camera_id] = c;
      });
      setCameraStatuses((prev) => ({ ...prev, ...cMap }));
      return;
    }

    if (payload.event === 'barrier_status') {
      setBarrierStates((prev) => ({ ...prev, [payload.camera_id]: payload }));
      return;
    }

    if (payload.event === 'camera_status') {
      setCameraStatuses((prev) => ({ ...prev, [payload.camera_id]: payload }));
      window.dispatchEvent(new CustomEvent('edgegate:sync', { detail: { domain: 'cameras', ...payload } }));
      return;
    }

    if (payload.event === 'scan_updated') {
      setLiveEvents((prev) => [payload, ...prev].slice(0, 50));
      window.dispatchEvent(new CustomEvent('edgegate:sync', { detail: { domain: 'scans', action: 'updated', ...payload } }));
      return;
    }

    if (payload.event === 'scan_event') {
      setLiveEvents((prev) => [payload, ...prev].slice(0, 50));
      setBarrierStates((prev) => ({
        ...prev,
        [payload.camera_id]: {
          camera_id: payload.camera_id,
          status: payload.barrier_status,
          last_reason: payload.scan_status,
        },
      }));
      const isUnverified =
        payload.is_verified === false ||
        payload.scan_status === 'DENIED' ||
        payload.scan_status === 'REVERSE_UNVERIFIED' ||
        payload.scan_status === 'PENDING_GUARD_CONFIRM';
      const plateLabel = payload.detected_text || payload.matched_company || 'UNREADABLE';
      const msg = isUnverified
        ? `UNVERIFIED ALERT (${payload.scan_status}): ${plateLabel} at ${payload.camera_name}`
        : `GATE OPENED (${plateLabel}) at ${payload.camera_name}`;
      if (isUnverified) {
        setUnverifiedAlert({
          id: payload.scan_log_id || Date.now(),
          status: payload.scan_status,
          plate: plateLabel,
          camera: payload.camera_name,
          confidence: Math.round((payload.confidence || 0) * 100),
          timestamp: payload.timestamp,
        });
        if (!alarmMuted) playUnverifiedAlarm();
        showDesktopAlert(`EdgeGate ANPR — ${payload.scan_status}`, msg);
      }
      setToast({
        status: isUnverified ? 'DENIED' : payload.scan_status,
        text: msg,
      });
      setTimeout(() => setToast(null), 6000);
    }
  }, [alarmMuted, playUnverifiedAlarm, showDesktopAlert]);

  const { connected: wsConnected } = useEventStream(bootState === 'ready', handleWsEvent);

  const handleToggleService = async (nextEnabled, reason = '', action = undefined) => {
    setTogglingService(true);
    try {
      const res = await api.post('/api/system/service/toggle', {
        ...(action ? { action } : { enabled: nextEnabled }),
        reason: nextEnabled || action === 'start' || action === 'resume' ? '' : reason || 'Paused by Admin',
      });
      setServiceStatus(res.data);
    } finally {
      setTogglingService(false);
    }
  };

  const handleLogout = useCallback((notice = '') => {
    clearAuthSession();
    setUser(null);
    setLogoutNotice(notice);
    setBootState('login');
  }, []);

  // Inactivity & tab-return session timeout (15 minutes)
  useEffect(() => {
    if (bootState !== 'ready') return undefined;
    const INACTIVITY_MS = 15 * 60 * 1000;
    lastActivityRef.current = Date.now();

    const bump = () => {
      lastActivityRef.current = Date.now();
    };
    const checkIdle = () => {
      if (Date.now() - lastActivityRef.current >= INACTIVITY_MS) {
        handleLogout('Auto-logged out after 15 minutes of screen inactivity.');
      }
    };
    const onVis = () => {
      if (document.visibilityState === 'visible') {
        checkIdle();
      }
    };

    const events = ['mousemove', 'mousedown', 'keydown', 'touchstart', 'scroll'];
    events.forEach((ev) => window.addEventListener(ev, bump, { passive: true }));
    document.addEventListener('visibilitychange', onVis);
    const timer = setInterval(checkIdle, 15000);
    return () => {
      events.forEach((ev) => window.removeEventListener(ev, bump));
      document.removeEventListener('visibilitychange', onVis);
      clearInterval(timer);
    };
  }, [bootState, handleLogout]);

  if (bootState === 'loading') {
    return (
      <>
        <ToastViewport />
        <div className="min-h-screen bg-slate-950 flex items-center justify-center text-sm text-slate-400">
          Connecting to EdgeGate ANPR Server...
        </div>
      </>
    );
  }

  if (bootState === 'setup') {
    return (
      <>
        <ToastViewport />
        <SetupWizard
          onCompleted={() => {
            setUser(getStoredUser());
            setBootState('ready');
          }}
        />
      </>
    );
  }

  if (bootState === 'login') {
    return (
      <>
        <ToastViewport />
        <LoginPage
          logoutNotice={logoutNotice}
          onLoginSuccess={(loggedUser) => {
            setLogoutNotice('');
            lastActivityRef.current = Date.now();
            setUser(loggedUser);
            setBootState('ready');
          }}
          onServerUrlChanged={checkBoot}
        />
      </>
    );
  }

  const activeNavItem = NAV_ITEMS.find((n) => n.id === activeTab) || NAV_ITEMS[0];

  return (
    <div className="h-screen overflow-hidden bg-slate-950 text-slate-100 flex flex-col">
      <ToastViewport />
      {/* Sticky Top Header with Hamburger Sliding Menu Toggle */}
      <header className="h-14 shrink-0 border-b border-slate-800 bg-slate-900/95 px-4 flex items-center justify-between gap-3 z-30">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label="Toggle navigation menu"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/90 hover:bg-slate-700 px-3 py-1.5 text-xs font-semibold text-white transition"
          >
            <Menu className="h-4 w-4 text-emerald-400" />
            <span className="hidden sm:inline">Menu</span>
          </button>
          <div className="h-8 w-8 rounded-lg bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400 shrink-0">
            <Shield className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="text-sm font-bold text-white truncate">
              EdgeGate ANPR · <span className="text-emerald-300">{activeNavItem.label}</span>
            </div>
            <div className="text-[10px] font-mono text-slate-400 truncate">
              Web v{WEB_VERSION} · Edge v{serverVersion}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={togglingService}
            onClick={() =>
              handleToggleService(
                !serviceStatus.service_enabled,
                serviceStatus.service_enabled ? 'Admin Standby / Non-Clash Pause' : ''
              )
            }
            className={`hidden md:inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
              serviceStatus.service_enabled
                ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                : 'border-amber-500/50 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
            }`}
          >
            {serviceStatus.service_enabled ? (
              <>
                <PauseCircle className="h-3.5 w-3.5" />
                Service: ACTIVE
              </>
            ) : (
              <>
                <PlayCircle className="h-3.5 w-3.5" />
                Service: PAUSED
              </>
            )}
          </button>
          <span
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
              wsConnected
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
                : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
            }`}
          >
            {wsConnected ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
            {wsConnected ? 'Live' : 'Syncing'}
          </span>
          <button
            type="button"
            onClick={toggleMute}
            title={alarmMuted ? 'Unmute Unverified Alarm' : 'Mute Unverified Alarm'}
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
              alarmMuted
                ? 'border-slate-700 bg-slate-800 text-slate-400'
                : 'border-amber-500/40 bg-amber-500/15 text-amber-200'
            }`}
          >
            {alarmMuted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
            <span className="hidden sm:inline">{alarmMuted ? 'Muted' : 'Sound ON'}</span>
          </button>
        </div>
      </header>

      {/* Hamburger Sliding Drawer Backdrop */}
      {sidebarOpen && (
        <div
          onClick={() => setSidebarOpen(false)}
          className="fixed inset-0 bg-black/65 backdrop-blur-[1px] z-40"
        />
      )}

      {/* Sliding Left Menu Drawer (independent vertical scroll + pinned visible footer) */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 w-72 border-r border-slate-800 bg-slate-900 shadow-2xl flex flex-col transform transition-transform duration-200 ease-out ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="px-4 py-3.5 border-b border-slate-800 flex items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
              <Shield className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-bold text-white">EdgeGate ANPR</div>
              <div className="text-[10px] font-mono text-emerald-400">
                Web v{WEB_VERSION} · Edge v{serverVersion}
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close navigation menu"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 min-h-0 overflow-y-auto p-3 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setActiveTab(item.id);
                  setSidebarOpen(false);
                }}
                className={`w-full flex items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-xs font-semibold whitespace-nowrap transition ${
                  active
                    ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                    : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-200 border border-transparent'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="shrink-0 p-4 border-t border-slate-800 flex flex-col gap-2.5 bg-slate-900/95">
          <button
            type="button"
            disabled={togglingService}
            onClick={() =>
              handleToggleService(
                !serviceStatus.service_enabled,
                serviceStatus.service_enabled ? 'Admin Standby / Non-Clash Pause' : ''
              )
            }
            className={`inline-flex items-center justify-center gap-2 rounded-lg border px-3 py-2 text-xs font-semibold transition ${
              serviceStatus.service_enabled
                ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                : 'border-amber-500/50 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
            }`}
          >
            {serviceStatus.service_enabled ? (
              <>
                <PauseCircle className="h-3.5 w-3.5" />
                Service: ACTIVE (Click to Pause)
              </>
            ) : (
              <>
                <PlayCircle className="h-3.5 w-3.5" />
                Service: PAUSED (Click to Resume)
              </>
            )}
          </button>
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-400 truncate">Admin: {user?.username || 'admin'}</span>
            <span
              className={`inline-flex items-center gap-1 font-medium ${
                wsConnected ? 'text-emerald-400' : 'text-amber-400'
              }`}
            >
              {wsConnected ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
              {wsConnected ? 'Live' : 'Syncing'}
            </span>
          </div>
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={toggleMute}
              className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium ${
                alarmMuted
                  ? 'border-slate-700 bg-slate-800 text-slate-400'
                  : 'border-amber-500/40 bg-amber-500/15 text-amber-200'
              }`}
            >
              {alarmMuted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
              {alarmMuted ? 'Alarm Muted' : 'Alarm Sound ON'}
            </button>
            <button
              type="button"
              onClick={() => {
                if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
                  Notification.requestPermission().catch(() => {});
                }
                playUnverifiedAlarm();
                showDesktopAlert('EdgeGate Alarm Test', 'Sound & Windows desktop alerts are active.');
              }}
              className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-2.5 py-1.5 text-[11px] text-slate-200"
            >
              Test
            </button>
          </div>
          <button
            type="button"
            onClick={() => handleLogout('')}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </div>
      </aside>

      {/* Main Content (independent full-width scroll) */}
      <main className="flex-1 min-h-0 p-4 lg:p-6 overflow-y-auto">
        {!serviceStatus.service_enabled && (
          <div className="mb-5 rounded-xl border border-amber-500/50 bg-amber-500/15 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
            <div className="text-sm text-amber-100">
              <span className="font-bold">EdgeGate Service PAUSED:</span>{' '}
              {serviceStatus.service_disabled_reason || 'Paused by Admin'} — All cameras, AI scanning, and barrier relays are stopped (zero clash with other systems).
            </div>
            <button
              type="button"
              disabled={togglingService}
              onClick={() => handleToggleService(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-slate-950"
            >
              <PlayCircle className="h-3.5 w-3.5" />
              Resume Service
            </button>
          </div>
        )}
        {unverifiedAlert && (
          <div className="mb-5 rounded-xl border-2 border-rose-500/70 bg-rose-950/75 px-4 py-3 flex flex-wrap items-center justify-between gap-3 shadow-lg">
            <div className="flex items-center gap-3 text-sm text-rose-100">
              <AlertTriangle className="h-5 w-5 text-rose-400 shrink-0 animate-pulse" />
              <div>
                <span className="font-bold text-rose-200">UNVERIFIED SECURITY ALERT:</span>{' '}
                Plate <strong className="font-mono text-white">{unverifiedAlert.plate}</strong> ({unverifiedAlert.status}, {unverifiedAlert.confidence}%) at{' '}
                <strong>{unverifiedAlert.camera}</strong>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setUnverifiedAlert(null)}
              className="rounded-lg border border-rose-400/50 bg-rose-500/20 hover:bg-rose-500/30 px-3 py-1 text-xs font-semibold text-rose-100"
            >
              Acknowledge / Dismiss
            </button>
          </div>
        )}
        {toast && (
          <div
            className={`mb-5 rounded-xl border px-4 py-3 text-sm font-semibold shadow-lg ${
              toast.status === 'DENIED'
                ? 'border-rose-500/50 bg-rose-500/15 text-rose-200'
                : 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200'
            }`}
          >
            {toast.text}
          </div>
        )}

        {activeTab === 'dashboard' && (
          <DashboardPage
            liveEvents={liveEvents}
            barrierStates={barrierStates}
            cameraStatuses={cameraStatuses}
            serviceStatus={serviceStatus}
            onNavigateTab={setActiveTab}
          />
        )}
        {activeTab === 'agent' && <AgentPage />}
        {activeTab === 'analysis' && <AnalysisPage />}
        {activeTab === 'vehicles' && <VehiclesPage />}
        {activeTab === 'companies' && <CompaniesPage />}
        {activeTab === 'cameras' && <CamerasPage serviceStatus={serviceStatus} />}
        {activeTab === 'testlab' && <TestLabPage />}
        {activeTab === 'logs' && (
          <LogsPage
            serviceStatus={serviceStatus}
            onToggleService={handleToggleService}
          />
        )}
        {activeTab === 'settings' && (
          <SettingsPage
            wsConnected={wsConnected}
            serviceStatus={serviceStatus}
            onToggleService={handleToggleService}
          />
        )}
      </main>
    </div>
  );
}
