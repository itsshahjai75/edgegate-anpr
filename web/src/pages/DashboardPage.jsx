import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  Bot,
  Camera,
  CheckCircle2,
  Clock,
  DoorClosed,
  DoorOpen,
  Eye,
  FileSpreadsheet,
  FileText,
  Loader2,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  ShieldX,
  Signal,
  Sparkles,
  UserPlus,
} from 'lucide-react';
import api, { buildMediaUrl, downloadAuthenticatedFile, formatDatePart, formatDateTime, formatTimePart, parseUtcDate } from '../api/client';
import ColumnSelector, { loadSavedColumns } from '../components/ColumnSelector';
import MapResidentModal from '../components/MapResidentModal';
import PaginationBar from '../components/PaginationBar';
import PlateHistoryModal, { getAccuracyBorderClass } from '../components/PlateHistoryModal';
import ScanImageLightbox from '../components/ScanImageLightbox';
import SmoothCameraFeed from '../components/SmoothCameraFeed';
import StatusBadge from '../components/StatusBadge';
import { appToast } from '../components/ToastProvider';

function connectivityBadge(conn) {
  const val = String(conn || 'GOOD').toUpperCase();
  if (val === 'STRONG') return 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300';
  if (val === 'GOOD') return 'border-sky-500/40 bg-sky-500/15 text-sky-300';
  if (val === 'POOR') return 'border-amber-500/50 bg-amber-500/20 text-amber-200';
  if (val === 'PAUSED') return 'border-slate-700 bg-slate-800 text-slate-400';
  return 'border-rose-500/60 bg-rose-500/20 text-rose-200';
}

export default function DashboardPage({ liveEvents, barrierStates, cameraStatuses, serviceStatus, onNavigateTab }) {
  const [cameras, setCameras] = useState([]);
  const [camHealthMap, setCamHealthMap] = useState({});
  const [scans, setScans] = useState([]);
  const [aiInsights, setAiInsights] = useState(null);
  const [aiQuestion, setAiQuestion] = useState('');
  const [aiAnswer, setAiAnswer] = useState(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [scanFilter, setScanFilter] = useState('all'); // all | verified | unverified | pending
  const [vehicleFilter, setVehicleFilter] = useState('all'); // all | 2-Wheeler | 3-Wheeler | 4-Wheeler | Heavy Vehicle
  const [searchQuery, setSearchQuery] = useState('');
  const [dateFilter, setDateFilter] = useState('');
  const [timeFrom, setTimeFrom] = useState('');
  const [timeTo, setTimeTo] = useState('');
  const [sortOrder, setSortOrder] = useState('recent'); // recent | oldest
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);
  const [cols, setCols] = useState(() => loadSavedColumns('edgegate_dashboard_cols_v2'));
  const [liveClock, setLiveClock] = useState(() => new Date());
  const [exporting, setExporting] = useState('');
  const [showOverlay, setShowOverlay] = useState(true);
  const [busyBarrierId, setBusyBarrierId] = useState(null);
  const [barrierFeedback, setBarrierFeedback] = useState({});
  const [togglingCamId, setTogglingCamId] = useState(null);
  const [livePreviewCams, setLivePreviewCams] = useState({});
  const [snapTickMap, setSnapTickMap] = useState({});
  const [checkingAll, setCheckingAll] = useState(false);
  const [loading, setLoading] = useState(true);
  const [selectedPlateHistory, setSelectedPlateHistory] = useState(null);
  const [mapPlateTarget, setMapPlateTarget] = useState(null);
  const [lightboxState, setLightboxState] = useState({ scan: null, index: 0 });

  const fetchInitial = async () => {
    setLoading(true);
    try {
      const [camRes, scanRes, statusRes, aiRes] = await Promise.all([
        api.get('/api/cameras'),
        api.get('/api/scans?hours=24&limit=250'),
        api.get('/api/cameras/status/all').catch(() => ({ data: [] })),
        api.get('/api/agent/insights?hours=24', { silentToast: true }).catch(() => ({ data: null })),
      ]);
      setCameras(camRes.data);
      setScans(scanRes.data);
      setAiInsights(aiRes.data || null);
      const map = {};
      (statusRes.data || []).forEach((s) => {
        map[s.camera_id] = s;
      });
      setCamHealthMap(map);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchInitial();
    const onSync = (e) => {
      const d = e.detail || {};
      if (['cameras', 'vehicles', 'residents', 'settings', 'scans', 'service'].includes(d.domain) || d.event === 'settings_updated') {
        fetchInitial();
      }
    };
    window.addEventListener('edgegate:sync', onSync);
    const clockTimer = setInterval(() => setLiveClock(new Date()), 1000);
    return () => {
      window.removeEventListener('edgegate:sync', onSync);
      clearInterval(clockTimer);
    };
  }, []);

  useEffect(() => {
    if (!liveEvents.length) return;
    const latest = liveEvents[0];
    if (latest.event === 'scan_event') {
      setScans((prev) => {
        const exists = prev.some((s) => s.id === latest.scan_log_id);
        if (exists) return prev;
        return [
          {
            id: latest.scan_log_id,
            camera_id: latest.camera_id,
            camera_name: latest.camera_name,
            camera_type: latest.camera_type || 'ENTRY',
            timestamp: latest.timestamp,
            scan_status: latest.scan_status,
            match_type: latest.match_type,
            detected_text: latest.detected_text,
            vehicle_type: latest.vehicle_type || 'Unknown',
            vehicle_brand: latest.vehicle_brand || 'Unknown',
            vehicle_model: latest.vehicle_model || null,
            matched_company: latest.matched_company,
            resident_id: latest.resident_id,
            member_name: latest.member_name,
            flat_number: latest.flat_number,
            confidence: latest.confidence,
            verification_tier: latest.verification_tier,
            is_verified: latest.is_verified,
            is_member_matched: latest.is_member_matched,
            guard_action: latest.guard_action,
            response_time_ms: latest.response_time_ms,
            barrier_action: latest.barrier_action,
            barrier_error: latest.barrier_error,
            status_reason: latest.status_reason,
            snapshot_url: latest.snapshot_url,
            snapshot_urls: latest.snapshot_urls,
            plate_crop_url: latest.plate_crop_url,
          },
          ...prev,
        ].slice(0, 100);
      });
    } else if (latest.event === 'scan_updated') {
      setScans((prev) => prev.map((s) => (s.id === latest.id ? latest : s)));
    }
  }, [liveEvents]);

  const handleBarrier = async (cameraId, action) => {
    setBusyBarrierId(cameraId);
    try {
      const res = await api.post(`/api/barrier/${cameraId}/${action}`);
      const data = res.data || {};
      const detail = (data.driver_results || []).map((r) => `${r.driver}: ${r.detail} (${r.duration_ms}ms)`).join(' | ');
      setBarrierFeedback((prev) => ({
        ...prev,
        [cameraId]: {
          ok: data.status !== 'ERROR',
          text:
            data.status === 'ERROR'
              ? `ERROR: ${data.error || detail || 'Relay failed'}`
              : `${data.status}: ${detail || 'Command sent'}`,
        },
      }));
    } catch (err) {
      setBarrierFeedback((prev) => ({
        ...prev,
        [cameraId]: {
          ok: false,
          text: `ERROR: ${err.response?.data?.detail || err.message || 'Request failed'}`,
        },
      }));
    } finally {
      setBusyBarrierId(null);
    }
  };

  const handleToggleCamera = async (camId) => {
    setTogglingCamId(camId);
    try {
      const res = await api.patch(`/api/cameras/${camId}/toggle`);
      setCameras((prev) => prev.map((c) => (c.id === camId ? res.data : c)));
    } finally {
      setTogglingCamId(null);
    }
  };

  const handleAskAiDashboard = async (e) => {
    e.preventDefault();
    const q = aiQuestion.trim();
    if (!q) return;
    setAiBusy(true);
    try {
      const res = await api.post('/api/agent/ask', { question: q, hours: 24 }, { silentToast: true });
      setAiAnswer(res.data);
    } catch (err) {
      appToast.error('EdgeGate AI failed', err?.response?.data?.detail || err?.message || 'Unable to query AI', 8500);
    } finally {
      setAiBusy(false);
    }
  };

  const handleCheckAllCameras = async () => {
    setCheckingAll(true);
    const tid = appToast.progress(null, 'Checking all cameras...', 'Probing camera streams & RTSP latency', 30);
    try {
      const res = await api.post('/api/cameras/check-all', {}, { silentToast: true });
      const list = res.data?.cameras || [];
      const map = {};
      list.forEach((s) => {
        map[s.camera_id] = s;
      });
      setCamHealthMap(map);
      const online = list.filter((s) => s.status === 'ONLINE').length;
      appToast.update(tid, {
        type: online === list.length ? 'success' : 'warning',
        title: 'Camera Check Complete',
        message: `${online}/${list.length} cameras ONLINE`,
        progress: 100,
      });
    } catch (err) {
      appToast.update(tid, {
        type: 'error',
        title: 'Camera Check Failed',
        message: err?.response?.data?.detail || err?.message || 'Failed to check cameras',
        duration: 8500,
      });
    } finally {
      setCheckingAll(false);
    }
  };

  const handleGuardDecision = async (scanId, decision) => {
    const res = await api.post(`/api/scans/${scanId}/${decision}`);
    setScans((prev) => prev.map((s) => (s.id === scanId ? res.data : s)));
  };

  const stats24h = useMemo(() => {
    const total = scans.length;
    const verified = scans.filter((s) => s.is_verified).length;
    const unverified = total - verified;
    const pending = scans.filter((s) => s.scan_status === 'PENDING_GUARD_CONFIRM').length;
    const avgMs = total
      ? scans.reduce((acc, s) => acc + (Number(s.response_time_ms) || 0), 0) / total
      : 0;
    return { total, verified, unverified, pending, avgMs };
  }, [scans]);

  const filteredScans = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = scans.filter((s) => {
      if (scanFilter === 'verified' && !s.is_verified) return false;
      if (scanFilter === 'unverified' && s.is_verified) return false;
      if (scanFilter === 'pending' && s.scan_status !== 'PENDING_GUARD_CONFIRM') return false;
      if (vehicleFilter !== 'all' && (s.vehicle_type || 'Unknown') !== vehicleFilter) return false;
      if (q) {
        const hay = `${s.detected_text || ''} ${s.member_name || ''} ${s.flat_number || ''} ${s.camera_name || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (dateFilter || timeFrom || timeTo) {
        const d = parseUtcDate(s.timestamp);
        if (!Number.isNaN(d.getTime())) {
          const yyyy = d.getFullYear();
          const mm = String(d.getMonth() + 1).padStart(2, '0');
          const dd = String(d.getDate()).padStart(2, '0');
          const localDate = `${yyyy}-${mm}-${dd}`;
          if (dateFilter && localDate !== dateFilter) return false;
          const hhmm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
          if (timeFrom && hhmm < timeFrom) return false;
          if (timeTo && hhmm > timeTo) return false;
        }
      }
      return true;
    });
    list.sort((a, b) => {
      const ta = parseUtcDate(a.timestamp).getTime() || 0;
      const tb = parseUtcDate(b.timestamp).getTime() || 0;
      return sortOrder === 'oldest' ? ta - tb : tb - ta;
    });
    return list;
  }, [scans, scanFilter, vehicleFilter, searchQuery, dateFilter, timeFrom, timeTo, sortOrder]);

  useEffect(() => {
    setPage(1);
  }, [scanFilter, vehicleFilter, searchQuery, dateFilter, timeFrom, timeTo, sortOrder]);

  const handleExportDashboard = async (kind, exportAll = false) => {
    setExporting(`${kind}-${exportAll ? 'all' : 'filt'}`);
    try {
      const ext = kind === 'excel' ? 'xlsx' : 'pdf';
      const params = exportAll
        ? { sort: sortOrder }
        : {
            sort: sortOrder,
            ...(scanFilter === 'verified' ? { status: 'verified' } : {}),
            ...(scanFilter === 'unverified' ? { status: 'unverified' } : {}),
            ...(scanFilter === 'pending' ? { status: 'pending_confirm' } : {}),
            ...(vehicleFilter !== 'all' ? { vehicle_type: vehicleFilter } : {}),
            ...(searchQuery.trim() ? { search: searchQuery.trim() } : {}),
            ...(dateFilter ? { date_from: dateFilter, date_to: dateFilter } : {}),
            ...(timeFrom ? { time_from: timeFrom } : {}),
            ...(timeTo ? { time_to: timeTo } : {}),
          };
      await downloadAuthenticatedFile(
        `/api/analysis/export/${kind}`,
        `EdgeGate_24h_${exportAll ? 'All' : 'Filtered'}.${ext}`,
        params
      );
    } finally {
      setExporting('');
    }
  };

  const pagedScans = useMemo(() => {
    const start = (page - 1) * pageSize;
    return filteredScans.slice(start, start + pageSize);
  }, [filteredScans, page, pageSize]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white">Live 24x7 Gate Dashboard</h2>
          <p className="text-xs text-slate-400">
            Last 24h Verified &amp; Unverified entries · 3-Image Capture (Main, Marked &amp; Pure Plate) · Accuracy Borders
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/35 bg-slate-900 px-3 py-1.5 text-xs font-mono text-emerald-300">
            <Clock className="h-3.5 w-3.5 text-emerald-400" />
            <span>{formatDateTime(liveClock)}</span>
          </div>
          <button
            type="button"
            onClick={() => setShowOverlay((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              showOverlay
                ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                : 'border-slate-700 bg-slate-900 text-slate-300'
            }`}
          >
            <Eye className="h-3.5 w-3.5" />
            ROI Overlay: {showOverlay ? 'ON' : 'OFF'}
          </button>
          <button
            type="button"
            disabled={checkingAll}
            onClick={handleCheckAllCameras}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 hover:bg-sky-500/20 px-3 py-1.5 text-xs font-medium text-sky-300"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${checkingAll ? 'animate-spin' : ''}`} />
            Check All Cameras
          </button>
          <button
            type="button"
            onClick={fetchInitial}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* 24-Hour Live KPI Bar */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-3.5">
          <div className="text-[11px] text-slate-400">Last 24h Entries</div>
          <div className="text-2xl font-bold text-white mt-0.5">{stats24h.total}</div>
        </div>
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5">
          <div className="text-[11px] text-emerald-300">Verified (&ge;50%)</div>
          <div className="text-2xl font-bold text-emerald-200 mt-0.5">{stats24h.verified}</div>
        </div>
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5">
          <div className="text-[11px] text-rose-300">Unverified (&lt;50%)</div>
          <div className="text-2xl font-bold text-rose-200 mt-0.5">{stats24h.unverified}</div>
        </div>
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5">
          <div className="text-[11px] text-amber-300">Guard Confirm (Closed)</div>
          <div className="text-2xl font-bold text-amber-200 mt-0.5">{stats24h.pending}</div>
        </div>
        <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3.5">
          <div className="text-[11px] text-sky-300">Avg Scan Response</div>
          <div className="text-2xl font-bold text-sky-200 mt-0.5">
            {stats24h.avgMs ? `${(stats24h.avgMs / 1000).toFixed(2)}s` : '-'}
          </div>
        </div>
      </div>

      {/* Live Cameras + Connectivity + Blinking Issue Alerts */}
      {loading ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
          Loading cameras and gate telemetry...
        </div>
      ) : cameras.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center">
          <Camera className="h-8 w-8 text-slate-500 mx-auto mb-2" />
          <p className="text-sm text-slate-300 font-medium">No cameras configured yet</p>
          <p className="text-xs text-slate-500 mt-1">
            Add an RTSP, USB Webcam, or sample video camera in Cameras &amp; ROIs.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3.5">
          {cameras.map((cam) => {
            const camLive = { ...(camHealthMap[cam.id] || {}), ...(cameraStatuses[cam.id] || {}) };
            const servicePaused = serviceStatus && serviceStatus.service_enabled === false;
            const resolvedCamStatus = servicePaused
              ? 'SERVICE_PAUSED'
              : !cam.is_active
                ? 'PAUSED'
                : camLive.status || 'CONNECTING';
            const connectivity = servicePaused
              ? 'PAUSED'
              : !cam.is_active
                ? 'PAUSED'
                : camLive.connectivity || (resolvedCamStatus === 'ONLINE' ? 'GOOD' : 'OFFLINE');
            const hasIssue =
              !servicePaused &&
              cam.is_active &&
              (Boolean(camLive.issue_alert) ||
                Boolean(camLive.last_scan_error) ||
                ['OFFLINE', 'RECONNECTING', 'ERROR'].includes(resolvedCamStatus) ||
                connectivity === 'POOR');
            const issueText =
              camLive.last_scan_error ||
              camLive.last_error ||
              camLive.error ||
              (connectivity === 'POOR' ? 'Low frame rate / unstable network link' : '');

            const barrier = barrierStates[cam.id] || { status: 'CLOSED', driver: cam.barrier_driver };
            const isLiveCard = Boolean(livePreviewCams[cam.id]);
            const snapTick = snapTickMap[cam.id] || 0;
            const snapshotSrc = buildMediaUrl(
              `/api/cameras/${cam.id}/snapshot?overlay=${showOverlay ? 'true' : 'false'}`
            );

            return (
              <div
                key={cam.id}
                className={`rounded-2xl bg-slate-900/90 overflow-hidden shadow-lg transition ${
                  hasIssue
                    ? 'border-2 border-rose-500 ring-2 ring-rose-500/30'
                    : 'border border-slate-800'
                }`}
              >
                <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-white">{cam.name}</span>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                          cam.camera_type === 'EXIT'
                            ? 'bg-amber-500/20 text-amber-300'
                            : 'bg-sky-500/20 text-sky-300'
                        }`}
                      >
                        {cam.camera_type || 'ENTRY'}
                      </span>
                    </div>
                    <div className="text-xs text-slate-400">
                      {cam.gate_name} · {cam.barrier_driver}
                      {camLive.resolution ? ` · ${camLive.resolution}` : ''}
                      {camLive.fps ? ` · ${camLive.fps} FPS` : ''}
                      {camLive.avg_accuracy ? ` · Acc ${(camLive.avg_accuracy * 100).toFixed(0)}%` : ''}
                      {camLive.avg_response_ms
                        ? ` · ${(camLive.avg_response_ms / 1000).toFixed(2)}s`
                        : ''}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold ${connectivityBadge(
                        connectivity
                      )}`}
                    >
                      <Signal className="h-3 w-3" />
                      {connectivity}
                    </span>
                    <button
                      type="button"
                      disabled={togglingCamId === cam.id}
                      onClick={() => handleToggleCamera(cam.id)}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold transition ${
                        cam.is_active
                          ? 'border-sky-500/40 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20'
                          : 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                      }`}
                    >
                      {cam.is_active ? (
                        <>
                          <PauseCircle className="h-3.5 w-3.5" />
                          Stop Scan
                        </>
                      ) : (
                        <>
                          <PlayCircle className="h-3.5 w-3.5" />
                          Start Scan
                        </>
                      )}
                    </button>
                    <StatusBadge value={resolvedCamStatus} />
                    <StatusBadge value={cam.barrier_driver === 'NONE' ? 'NO_BARRIER' : barrier.status} />
                  </div>
                </div>

                {hasIssue && (
                  <div className="bg-rose-600/25 border-b border-rose-500/50 px-4 py-2 flex items-center gap-2 text-xs font-semibold text-rose-200">
                    <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0" />
                    <span>Camera Issue: {issueText || 'Stream disconnected — check LAN / power / credentials'}</span>
                  </div>
                )}

                <div className="relative bg-slate-950 h-36 sm:h-40 w-full flex items-center justify-center overflow-hidden">
                  <SmoothCameraFeed
                    src={snapshotSrc}
                    alt={cam.name}
                    live={isLiveCard}
                    refreshTick={snapTick}
                    intervalMs={240}
                    ecoIntervalMs={2800}
                    fallbackLabel={`${cam.name} standby`}
                    className="w-full h-full object-contain"
                  />
                  <div className="absolute top-2 right-2 flex items-center gap-1.5">
                    {!isLiveCard && (
                      <button
                        type="button"
                        onClick={() =>
                          setSnapTickMap((prev) => ({ ...prev, [cam.id]: (prev[cam.id] || 0) + 1 }))
                        }
                        className="inline-flex items-center gap-1 rounded bg-slate-950/85 border border-slate-700 hover:border-slate-500 px-2 py-0.5 text-[10px] font-semibold text-slate-200"
                      >
                        <RefreshCw className="h-3 w-3" />
                        Snap
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        setLivePreviewCams((prev) => ({ ...prev, [cam.id]: !prev[cam.id] }))
                      }
                      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[10px] font-semibold ${
                        isLiveCard
                          ? 'border-emerald-500/60 bg-emerald-500/20 text-emerald-200'
                          : 'border-sky-500/40 bg-slate-950/85 text-sky-300 hover:bg-sky-500/20'
                      }`}
                    >
                      <Eye className="h-3 w-3" />
                      {isLiveCard ? 'Stop Live' : 'Watch Live'}
                    </button>
                  </div>
                </div>

                <div className="px-4 py-3 bg-slate-900 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800">
                  <div className="text-xs text-slate-400">
                    Per-Plate Cooldown: <span className="text-slate-200 font-medium">{cam.cooldown_seconds}s</span>
                    {camLive.last_response_ms
                      ? ` · Last Scan: ${(camLive.last_response_ms / 1000).toFixed(2)}s`
                      : ''}
                  </div>
                  <div className="flex items-center gap-2">
                    {cam.barrier_driver === 'NONE' ? (
                      <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-300">
                        Monitor Only (No Boom Barrier)
                      </span>
                    ) : (
                      <>
                        <button
                          type="button"
                          disabled={busyBarrierId === cam.id || servicePaused}
                          onClick={() => handleBarrier(cam.id, 'open')}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-slate-950 transition"
                        >
                          <DoorOpen className="h-3.5 w-3.5" />
                          Manual Open
                        </button>
                        <button
                          type="button"
                          disabled={busyBarrierId === cam.id || servicePaused}
                          onClick={() => handleBarrier(cam.id, 'close')}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-slate-200 transition"
                        >
                          <DoorClosed className="h-3.5 w-3.5" />
                          Close
                        </button>
                      </>
                    )}
                  </div>
                </div>
                {barrierFeedback[cam.id] && (
                  <div
                    className={`px-4 py-1.5 text-[11px] font-mono border-t ${
                      barrierFeedback[cam.id].ok
                        ? 'border-emerald-500/30 bg-emerald-950/30 text-emerald-200'
                        : 'border-rose-500/40 bg-rose-950/40 text-rose-200'
                    }`}
                  >
                    {barrierFeedback[cam.id].text}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* EdgeGate Local AI Intelligence + Ask AI Bar */}
      <div className="rounded-2xl border border-emerald-500/35 bg-gradient-to-br from-slate-900 via-slate-900 to-emerald-950/30 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-emerald-400" />
            <span className="text-xs font-bold uppercase tracking-wider text-emerald-300">
              EdgeGate AI Gate Intelligence (24h · Local Agent &amp; MCP)
            </span>
          </div>
          {typeof onNavigateTab === 'function' && (
            <button
              type="button"
              onClick={() => onNavigateTab('agent')}
              className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 px-2.5 py-1 text-[11px] font-semibold text-emerald-200"
            >
              Open Full AI &amp; MCP Console
            </button>
          )}
        </div>

        <form onSubmit={handleAskAiDashboard} className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[220px]">
            <Sparkles className="h-3.5 w-3.5 text-emerald-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={aiQuestion}
              onChange={(e) => setAiQuestion(e.target.value)}
              placeholder="Ask AI Agent (e.g. 'entry & exit counts', 'how many Maruti vs BMW cars?', 'why no scans?')"
              className="w-full rounded-xl border border-slate-700 bg-slate-950/90 pl-8 pr-3 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
            />
          </div>
          <button
            type="submit"
            disabled={aiBusy || !aiQuestion.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 px-3 py-1.5 text-xs font-bold text-slate-950"
          >
            {aiBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
            Ask AI
          </button>
        </form>

        {aiAnswer && (
          <div className="rounded-xl border border-emerald-500/30 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 flex flex-wrap items-center justify-between gap-2">
            <span>
              <strong className="text-emerald-300">AI Answer:</strong> {aiAnswer.answer}
            </span>
            <button
              type="button"
              onClick={() => setAiAnswer(null)}
              className="text-[10px] text-slate-400 hover:text-white underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {aiInsights && (
          <div className="grid md:grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">
                Same-Plate Entry / Exit Tracker (24h · {aiInsights.totals?.unique_plates ?? 0} plates · {aiInsights.totals?.estimated_inside ?? 0} est. inside)
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(aiInsights.plate_movements || []).slice(0, 6).map((m) => (
                  <button
                    key={m.plate_number}
                    type="button"
                    onClick={() => setSelectedPlateHistory(m.plate_number)}
                    className="rounded-lg border border-slate-700 bg-slate-950/80 hover:border-emerald-500/50 px-2.5 py-1 text-[11px] flex items-center gap-1.5"
                  >
                    <span className="font-mono font-bold text-white">{m.plate_number}</span>
                    <span className="text-emerald-300 font-semibold">IN:{m.entry_count}</span>
                    <span className="text-sky-300 font-semibold">OUT:{m.exit_count}</span>
                    {m.vehicle_brand && m.vehicle_brand !== 'Unknown' && (
                      <span className="text-slate-400">· {m.vehicle_brand}</span>
                    )}
                  </button>
                ))}
                {(aiInsights.plate_movements || []).length === 0 && (
                  <span className="text-[11px] text-slate-500">Waiting for live vehicle detections in last 24h.</span>
                )}
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">
                Detected Brands &amp; AI Insights
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(aiInsights.brand_breakdown || []).slice(0, 6).map((b) => (
                  <span
                    key={b.brand}
                    className="rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1 text-[11px] text-slate-200"
                  >
                    {b.brand}: <strong className="text-emerald-300">{b.registered_vehicles}</strong> reg /{' '}
                    <strong className="text-sky-300">{b.scans_in_window}</strong> scans
                  </span>
                ))}
                {(aiInsights.health_issues || []).map((iss, idx) => (
                  <span
                    key={idx}
                    className="rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-[11px] text-amber-200"
                  >
                    AI Alert: {iss}
                  </span>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Recent Detections Table (Main + Marked + Pure Plate Thumbnails + Owner & Flat Columns) */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-white">Recent Detections (Last 24h · 3-Image Evidence)</h3>
              <p className="text-[11px] text-slate-400">
                Full Date &amp; Time logged per vehicle · Click any plate for history or click thumbnails (Main · Marked · Plate)
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={vehicleFilter}
                onChange={(e) => setVehicleFilter(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200"
              >
                <option value="all">All Vehicle Types (2W/3W/4W)</option>
                <option value="2-Wheeler">2-Wheeler (Bike/Scooter)</option>
                <option value="3-Wheeler">3-Wheeler (Auto)</option>
                <option value="4-Wheeler">4-Wheeler (Car/SUV)</option>
                <option value="Heavy Vehicle">Heavy Vehicle (Truck/Bus)</option>
              </select>
              {[
                { id: 'all', label: `All (${stats24h.total})` },
                { id: 'verified', label: `Verified (${stats24h.verified})` },
                { id: 'unverified', label: `Unverified (${stats24h.unverified})` },
                { id: 'pending', label: `Guard Confirm (${stats24h.pending})` },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setScanFilter(tab.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                    scanFilter === tab.id
                      ? 'bg-emerald-500 text-slate-950'
                      : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <div className="relative flex-1 min-w-[180px]">
              <Search className="h-3.5 w-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter by plate, owner, flat, camera..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-8 pr-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
              />
            </div>
            <input
              type="date"
              value={dateFilter}
              onChange={(e) => setDateFilter(e.target.value)}
              title="Filter by specific date"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
            />
            <input
              type="time"
              value={timeFrom}
              onChange={(e) => setTimeFrom(e.target.value)}
              title="From time"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
            />
            <span className="text-[11px] text-slate-500">to</span>
            <input
              type="time"
              value={timeTo}
              onChange={(e) => setTimeTo(e.target.value)}
              title="To time"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
            />
            <select
              value={sortOrder}
              onChange={(e) => setSortOrder(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
            >
              <option value="recent">Sort: Newest</option>
              <option value="oldest">Sort: Oldest</option>
            </select>
            <ColumnSelector
              columns={cols}
              onChange={setCols}
              storageKey="edgegate_dashboard_cols_v2"
            />
            <button
              type="button"
              disabled={exporting !== ''}
              onClick={() => handleExportDashboard('excel', false)}
              title="Export current filtered detections to Excel (.xlsx)"
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 px-2.5 py-1.5 text-xs font-semibold text-emerald-200"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              Excel
            </button>
            <button
              type="button"
              disabled={exporting !== ''}
              onClick={() => handleExportDashboard('pdf', false)}
              title="Export current filtered detections to PDF"
              className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 px-2.5 py-1.5 text-xs font-semibold text-sky-200"
            >
              <FileText className="h-3.5 w-3.5" />
              PDF
            </button>
            {(searchQuery || dateFilter || timeFrom || timeTo) && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  setDateFilter('');
                  setTimeFrom('');
                  setTimeTo('');
                }}
                className="text-xs text-slate-400 hover:text-white underline px-1"
              >
                Clear
              </button>
            )}
          </div>
        </div>

        <div className="max-h-[65vh] overflow-auto">
          <table className="w-full table-auto text-left text-xs leading-snug">
            <thead className="sticky top-0 z-10 bg-slate-950 text-[11px] uppercase tracking-wider text-slate-300 border-b border-slate-800">
              <tr>
                {cols.timestamp && <th className="px-2.5 py-2.5 whitespace-nowrap w-px">Time</th>}
                {cols.plate_flat && <th className="px-2.5 py-2.5 whitespace-nowrap">Vehicle &amp; Flat</th>}
                {cols.vehicle_type && <th className="px-2.5 py-2.5 whitespace-nowrap w-px">Type</th>}
                {cols.owner_name && <th className="px-2.5 py-2.5 whitespace-nowrap">Owner</th>}
                {cols.status_action && <th className="px-2.5 py-2.5 whitespace-nowrap w-px">Status &amp; Action</th>}
                {cols.camera && <th className="px-2.5 py-2.5 whitespace-nowrap">Camera</th>}
                {cols.confidence && <th className="px-2.5 py-2.5 whitespace-nowrap w-px">Acc</th>}
                {cols.images && <th className="px-2.5 py-2.5 whitespace-nowrap w-px">Images (Main·Mark·Plate)</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {pagedScans.length === 0 ? (
                <tr>
                  <td colSpan={Math.max(1, Object.values(cols).filter(Boolean).length)} className="p-6 text-center text-sm text-slate-500">
                    No scan events match this filter in the last 24 hours.
                  </td>
                </tr>
              ) : (
                pagedScans.map((scan) => {
                  const pct = Math.round((scan.confidence || 0) * 100);
                  const isExit = scan.camera_type === 'EXIT';
                  const isPendingConfirm = scan.scan_status === 'PENDING_GUARD_CONFIRM';
                  const rawUrls =
                    scan.snapshot_urls && scan.snapshot_urls.length
                      ? scan.snapshot_urls
                      : [scan.snapshot_url, scan.snapshot_url, scan.plate_crop_url || scan.snapshot_url].filter(Boolean);
                  const thumbLabels = ['Main', 'Marked', 'Plate'];
                  const tsObj = parseUtcDate(scan.timestamp);
                  const tsValid = !Number.isNaN(tsObj.getTime());
                  const hoverReason =
                    scan.barrier_error ||
                    scan.status_reason ||
                    (scan.barrier_action === 'ERROR'
                      ? 'Barrier relay communication failed — check Settings or USB/HTTP relay connection'
                      : '');

                  return (
                    <tr
                      key={scan.id}
                      className={isPendingConfirm ? 'bg-amber-500/10' : 'hover:bg-slate-800/35'}
                    >
                      {cols.timestamp && (
                        <td className="px-2.5 py-2 whitespace-nowrap text-slate-200 w-px">
                          <div className="font-semibold text-xs text-white">
                            {tsValid ? formatDatePart(tsObj) : '—'}
                          </div>
                          <div className="font-mono text-xs text-emerald-300">
                            {tsValid ? formatTimePart(tsObj) : '—'}
                          </div>
                          <span className="inline-flex items-center gap-0.5 text-[11px] text-sky-400">
                            <Clock className="h-3 w-3" />
                            {scan.response_time_ms ? `${(scan.response_time_ms / 1000).toFixed(2)}s` : '-'}
                          </span>
                        </td>
                      )}

                      {cols.plate_flat && (
                        <td className="px-2.5 py-2 whitespace-nowrap">
                          <div className="flex flex-col items-start gap-1">
                            {scan.detected_text ? (
                              <button
                                type="button"
                                onClick={() => setSelectedPlateHistory(scan.detected_text)}
                                title="View plate identity history"
                                className={`font-mono text-xs sm:text-[13px] font-bold tracking-wide px-2 py-0.5 rounded transition hover:scale-105 ${getAccuracyBorderClass(
                                  scan.confidence
                                )}`}
                              >
                                {scan.detected_text}
                              </button>
                            ) : (
                              <span className="font-mono text-xs font-bold px-2 py-0.5 rounded border border-rose-500 bg-rose-500/15 text-rose-200">
                                UNREADABLE
                              </span>
                            )}
                            <div className="flex items-center gap-1.5 text-xs">
                              <span className="font-medium text-slate-300">
                                {scan.flat_number ? `Flat ${scan.flat_number}` : 'Non-Member'}
                              </span>
                              {!scan.member_name && scan.detected_text && !cols.owner_name && (
                                <button
                                  type="button"
                                  onClick={() => setMapPlateTarget(scan.detected_text)}
                                  className="inline-flex items-center gap-0.5 rounded bg-sky-500/20 hover:bg-sky-500/30 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300"
                                >
                                  <UserPlus className="h-3 w-3" />
                                  Map
                                </button>
                              )}
                            </div>
                          </div>
                        </td>
                      )}

                      {cols.vehicle_type && (
                        <td className="px-2.5 py-2 whitespace-nowrap w-px">
                          <div className="flex flex-col items-start gap-1">
                            <span className="inline-flex items-center rounded border border-slate-700 bg-slate-800/80 px-2 py-0.5 text-xs font-semibold text-sky-200">
                              {scan.vehicle_type || 'Unknown'}
                            </span>
                            {scan.vehicle_brand && scan.vehicle_brand !== 'Unknown' && (
                              <span className="inline-flex items-center rounded border border-amber-500/35 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-bold text-amber-200">
                                {scan.vehicle_brand}
                                {scan.vehicle_model ? ` · ${scan.vehicle_model}` : ''}
                              </span>
                            )}
                          </div>
                        </td>
                      )}

                      {cols.owner_name && (
                        <td className="px-2.5 py-2 whitespace-nowrap">
                          {scan.member_name ? (
                            <span className="font-medium text-xs sm:text-[13px] text-emerald-300">{scan.member_name}</span>
                          ) : (
                            <div className="flex items-center gap-1.5">
                              <span className="text-slate-400 text-xs">Non-Member</span>
                              {scan.detected_text && (
                                <button
                                  type="button"
                                  onClick={() => setMapPlateTarget(scan.detected_text)}
                                  className="inline-flex items-center gap-0.5 rounded bg-sky-500/20 hover:bg-sky-500/30 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300"
                                >
                                  <UserPlus className="h-3 w-3" />
                                  Map
                                </button>
                              )}
                            </div>
                          )}
                        </td>
                      )}

                      {cols.status_action && (
                        <td className="px-2.5 py-2 space-y-1 whitespace-nowrap w-px max-w-[180px]">
                          <div className="flex items-center gap-1.5">
                            <span
                              title={hoverReason || undefined}
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${
                                scan.is_verified
                                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                                  : 'bg-amber-500/20 text-amber-200 border border-amber-500/40'
                              }`}
                            >
                              {scan.is_verified ? <ShieldCheck className="h-3 w-3" /> : <ShieldX className="h-3 w-3" />}
                              {scan.is_verified ? 'VERIFIED' : 'NOT_VERIFIED'}
                            </span>
                            <StatusBadge value={scan.barrier_action} title={hoverReason} />
                          </div>
                          <div
                            title={hoverReason || undefined}
                            className="text-[11px] text-slate-400 truncate max-w-[165px]"
                          >
                            {scan.log_tag || scan.scan_status}
                          </div>
                          {isPendingConfirm && (
                            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                              <button
                                type="button"
                                onClick={() => handleGuardDecision(scan.id, 'confirm')}
                                className="inline-flex items-center gap-0.5 rounded bg-emerald-500 hover:bg-emerald-400 px-2 py-0.5 text-[10px] font-bold text-slate-950"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                Confirm
                              </button>
                              <button
                                type="button"
                                onClick={() => handleGuardDecision(scan.id, 'reject')}
                                className="rounded border border-rose-500/50 bg-rose-500/15 hover:bg-rose-500/25 px-2 py-0.5 text-[10px] font-semibold text-rose-200"
                              >
                                Reject
                              </button>
                            </div>
                          )}
                        </td>
                      )}

                      {cols.camera && (
                        <td className="px-2.5 py-2 whitespace-nowrap">
                          <div className="text-slate-200 font-medium text-xs truncate max-w-[140px]" title={scan.camera_name}>
                            {scan.camera_name}
                          </div>
                          <span
                            className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-bold mt-0.5 ${
                              isExit ? 'bg-amber-500/20 text-amber-300' : 'bg-sky-500/20 text-sky-300'
                            }`}
                          >
                            {isExit ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownLeft className="h-3 w-3" />}
                            {isExit ? 'EXIT' : 'ENTRY'}
                          </span>
                        </td>
                      )}

                      {cols.confidence && (
                        <td className="px-2.5 py-2 whitespace-nowrap w-px">
                          <span
                            className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-bold ${
                              pct > 80
                                ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                                : pct >= 50
                                  ? 'bg-sky-500/20 text-sky-300 border border-sky-500/40'
                                  : 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
                            }`}
                          >
                            {pct}%
                          </span>
                        </td>
                      )}

                      {cols.images && (
                        <td className="px-2.5 py-2 whitespace-nowrap w-px">
                          <div className="flex items-center gap-1.5 shrink-0">
                            {rawUrls.slice(0, 3).map((u, idx) => (
                              <button
                                key={idx}
                                type="button"
                                onClick={() => setLightboxState({ scan, index: idx })}
                                title={`Click to preview: ${thumbLabels[idx] || `Image ${idx + 1}`}`}
                                className="group relative shrink-0 rounded overflow-hidden border border-slate-700 hover:border-emerald-400 bg-slate-950 focus:outline-none"
                              >
                                <img
                                  src={buildMediaUrl(u)}
                                  alt={thumbLabels[idx] || `Img ${idx + 1}`}
                                  className="h-10 w-16 min-w-[64px] object-contain bg-slate-950"
                                />
                                <span className="absolute bottom-0 inset-x-0 bg-slate-950/85 text-[9px] font-semibold text-slate-200 text-center leading-tight">
                                  {thumbLabels[idx]}
                                </span>
                              </button>
                            ))}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <PaginationBar
          page={page}
          pageSize={pageSize}
          total={filteredScans.length}
          onPageChange={setPage}
          onPageSizeChange={(sz) => {
            setPageSize(sz);
            setPage(1);
          }}
          pageSizeOptions={[10, 15, 25, 50, 100]}
          itemLabel="detections"
        />
      </div>

      <ScanImageLightbox
        scan={lightboxState.scan}
        initialIndex={lightboxState.index}
        onClose={() => setLightboxState({ scan: null, index: 0 })}
      />
      <PlateHistoryModal
        plateText={selectedPlateHistory}
        onClose={() => setSelectedPlateHistory(null)}
        onMapResident={(p) => {
          setSelectedPlateHistory(null);
          setMapPlateTarget(p);
        }}
      />
      <MapResidentModal
        plateNumber={mapPlateTarget}
        onClose={() => setMapPlateTarget(null)}
        onMapped={() => fetchInitial()}
      />
    </div>
  );
}
