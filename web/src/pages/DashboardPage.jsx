import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  Camera,
  CheckCircle2,
  Clock,
  DoorClosed,
  DoorOpen,
  Eye,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShieldX,
  Signal,
  UserPlus,
} from 'lucide-react';
import api, { buildMediaUrl } from '../api/client';
import MapResidentModal from '../components/MapResidentModal';
import PlateHistoryModal, { getAccuracyBorderClass } from '../components/PlateHistoryModal';
import ScanImageLightbox from '../components/ScanImageLightbox';
import StatusBadge from '../components/StatusBadge';

function connectivityBadge(conn) {
  const val = String(conn || 'GOOD').toUpperCase();
  if (val === 'STRONG') return 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300';
  if (val === 'GOOD') return 'border-sky-500/40 bg-sky-500/15 text-sky-300';
  if (val === 'POOR') return 'border-amber-500/50 bg-amber-500/20 text-amber-200 animate-pulse';
  if (val === 'PAUSED') return 'border-slate-700 bg-slate-800 text-slate-400';
  return 'border-rose-500/60 bg-rose-500/20 text-rose-200 animate-pulse';
}

export default function DashboardPage({ liveEvents, barrierStates, cameraStatuses, serviceStatus }) {
  const [cameras, setCameras] = useState([]);
  const [camHealthMap, setCamHealthMap] = useState({});
  const [scans, setScans] = useState([]);
  const [scanFilter, setScanFilter] = useState('all'); // all | verified | unverified | pending
  const [vehicleFilter, setVehicleFilter] = useState('all'); // all | 2-Wheeler | 3-Wheeler | 4-Wheeler | Heavy Vehicle
  const [showOverlay, setShowOverlay] = useState(true);
  const [busyBarrierId, setBusyBarrierId] = useState(null);
  const [togglingCamId, setTogglingCamId] = useState(null);
  const [checkingAll, setCheckingAll] = useState(false);
  const [loading, setLoading] = useState(true);
  const [selectedPlateHistory, setSelectedPlateHistory] = useState(null);
  const [mapPlateTarget, setMapPlateTarget] = useState(null);
  const [lightboxState, setLightboxState] = useState({ scan: null, index: 0 });

  const fetchInitial = async () => {
    setLoading(true);
    try {
      const [camRes, scanRes, statusRes] = await Promise.all([
        api.get('/api/cameras'),
        api.get('/api/scans?hours=24&limit=100'),
        api.get('/api/cameras/status/all').catch(() => ({ data: [] })),
      ]);
      setCameras(camRes.data);
      setScans(scanRes.data);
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
      await api.post(`/api/barrier/${cameraId}/${action}`);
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

  const handleCheckAllCameras = async () => {
    setCheckingAll(true);
    try {
      const res = await api.post('/api/cameras/check-all');
      const map = {};
      (res.data?.cameras || []).forEach((s) => {
        map[s.camera_id] = s;
      });
      setCamHealthMap(map);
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
    return scans.filter((s) => {
      if (scanFilter === 'verified' && !s.is_verified) return false;
      if (scanFilter === 'unverified' && s.is_verified) return false;
      if (scanFilter === 'pending' && s.scan_status !== 'PENDING_GUARD_CONFIRM') return false;
      if (vehicleFilter !== 'all' && (s.vehicle_type || 'Unknown') !== vehicleFilter) return false;
      return true;
    });
  }, [scans, scanFilter, vehicleFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white">Live 24x7 Gate Dashboard</h2>
          <p className="text-xs text-slate-400">
            Last 24h Verified &amp; Unverified entries · 3-Image Capture (Main, Marked &amp; Pure Plate) · Accuracy Borders
          </p>
        </div>
        <div className="flex items-center gap-2">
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
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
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
                ['OFFLINE', 'RECONNECTING', 'ERROR'].includes(resolvedCamStatus) ||
                connectivity === 'POOR');
            const issueText =
              camLive.last_error ||
              camLive.error ||
              (connectivity === 'POOR' ? 'Low frame rate / unstable network link' : '');

            const barrier = barrierStates[cam.id] || { status: 'CLOSED', driver: cam.barrier_driver };
            const streamUrl = buildMediaUrl(
              `/api/cameras/${cam.id}/stream?overlay=${showOverlay ? 'true' : 'false'}`
            );

            return (
              <div
                key={cam.id}
                className={`rounded-2xl bg-slate-900/90 overflow-hidden shadow-lg transition ${
                  hasIssue
                    ? 'border-2 border-rose-500 ring-2 ring-rose-500/40 animate-pulse'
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
                          Pause
                        </>
                      ) : (
                        <>
                          <PlayCircle className="h-3.5 w-3.5" />
                          Enable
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

                <div className="relative bg-slate-950 aspect-video flex items-center justify-center">
                  <img src={streamUrl} alt={cam.name} className="w-full h-full object-contain" />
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
              </div>
            );
          })}
        </div>
      )}

      {/* Recent Detections Table (Main + Marked + Pure Plate Thumbnails + Owner & Flat Columns) */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-white">Recent Detections (Last 24h · 3-Image Evidence)</h3>
            <p className="text-[11px] text-slate-400">
              Click any plate number for rolling history, or click any of the 3 thumbnails (Main · Marked · Pure Plate) to inspect full size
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

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-950/80 text-[11px] uppercase text-slate-400 border-b border-slate-800">
              <tr>
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-4 py-3">License Plate</th>
                <th className="px-4 py-3">Vehicle Type</th>
                <th className="px-4 py-3">Owner Name</th>
                <th className="px-4 py-3">Flat No.</th>
                <th className="px-4 py-3">Status &amp; Action</th>
                <th className="px-4 py-3">Camera / Gate</th>
                <th className="px-4 py-3">Confidence</th>
                <th className="px-4 py-3">Images (Main · Marked · Plate)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {filteredScans.length === 0 ? (
                <tr>
                  <td colSpan={9} className="p-8 text-center text-sm text-slate-500">
                    No scan events match this filter in the last 24 hours.
                  </td>
                </tr>
              ) : (
                filteredScans.map((scan) => {
                  const pct = Math.round((scan.confidence || 0) * 100);
                  const isExit = scan.camera_type === 'EXIT';
                  const isPendingConfirm = scan.scan_status === 'PENDING_GUARD_CONFIRM';
                  const rawUrls =
                    scan.snapshot_urls && scan.snapshot_urls.length
                      ? scan.snapshot_urls
                      : [scan.snapshot_url, scan.snapshot_url, scan.plate_crop_url || scan.snapshot_url].filter(Boolean);
                  const thumbLabels = ['Main', 'Marked', 'Plate'];

                  return (
                    <tr
                      key={scan.id}
                      className={isPendingConfirm ? 'bg-amber-500/10' : 'hover:bg-slate-800/35'}
                    >
                      <td className="px-4 py-3 whitespace-nowrap text-slate-300">
                        <div>{new Date(scan.timestamp).toLocaleString()}</div>
                        <span className="inline-flex items-center gap-1 text-[10px] text-sky-400 mt-0.5">
                          <Clock className="h-3 w-3" />
                          {scan.response_time_ms ? `${(scan.response_time_ms / 1000).toFixed(2)}s` : '-'}
                        </span>
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap">
                        {scan.detected_text ? (
                          <button
                            type="button"
                            onClick={() => setSelectedPlateHistory(scan.detected_text)}
                            title="View plate identity history"
                            className={`font-mono text-xs font-bold tracking-wider px-2.5 py-1 rounded-lg transition hover:scale-105 ${getAccuracyBorderClass(
                              scan.confidence
                            )}`}
                          >
                            {scan.detected_text}
                          </button>
                        ) : (
                          <span className="font-mono text-[11px] font-bold px-2.5 py-1 rounded-lg border-2 border-rose-500 bg-rose-500/15 text-rose-200">
                            UNREADABLE
                          </span>
                        )}
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap">
                        <span className="inline-flex items-center rounded-md border border-slate-700 bg-slate-800/80 px-2 py-0.5 text-[11px] font-semibold text-sky-200">
                          {scan.vehicle_type || 'Unknown'}
                        </span>
                      </td>

                      <td className="px-4 py-3">
                        {scan.member_name ? (
                          <span className="font-medium text-emerald-300">{scan.member_name}</span>
                        ) : (
                          <div className="flex items-center gap-1.5">
                            <span className="text-slate-400">Non-Member</span>
                            {scan.detected_text && (
                              <button
                                type="button"
                                onClick={() => setMapPlateTarget(scan.detected_text)}
                                className="inline-flex items-center gap-1 rounded bg-sky-500/20 hover:bg-sky-500/30 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300"
                              >
                                <UserPlus className="h-3 w-3" />
                                Map
                              </button>
                            )}
                          </div>
                        )}
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap font-semibold text-white">
                        {scan.flat_number || '-'}
                      </td>

                      <td className="px-4 py-3 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                              scan.is_verified
                                ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                                : 'bg-amber-500/20 text-amber-200 border border-amber-500/40'
                            }`}
                          >
                            {scan.is_verified ? <ShieldCheck className="h-3 w-3" /> : <ShieldX className="h-3 w-3" />}
                            {scan.is_verified ? 'VERIFIED' : 'NOT_VERIFIED'}
                          </span>
                          <StatusBadge value={scan.barrier_action} />
                        </div>
                        <div className="text-[10px] text-slate-400">
                          {scan.log_tag || scan.scan_status}
                        </div>
                        {isPendingConfirm && (
                          <div className="flex flex-wrap items-center gap-1.5 pt-1">
                            <button
                              type="button"
                              onClick={() => handleGuardDecision(scan.id, 'confirm')}
                              className="inline-flex items-center gap-1 rounded bg-emerald-500 hover:bg-emerald-400 px-2 py-0.5 text-[10px] font-bold text-slate-950"
                            >
                              <CheckCircle2 className="h-3 w-3" />
                              Confirm Open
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

                      <td className="px-4 py-3">
                        <div className="text-slate-200 font-medium">{scan.camera_name}</div>
                        <span
                          className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-bold mt-0.5 ${
                            isExit ? 'bg-amber-500/20 text-amber-300' : 'bg-sky-500/20 text-sky-300'
                          }`}
                        >
                          {isExit ? <ArrowUpRight className="h-2.5 w-2.5" /> : <ArrowDownLeft className="h-2.5 w-2.5" />}
                          {isExit ? 'EXIT' : 'ENTRY'}
                        </span>
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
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

                      <td className="px-4 py-3">
                        <div className="flex items-center gap-1.5 shrink-0">
                          {rawUrls.slice(0, 3).map((u, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => setLightboxState({ scan, index: idx })}
                              title={`Click to preview: ${thumbLabels[idx] || `Image ${idx + 1}`}`}
                              className="group relative rounded-md overflow-hidden border border-slate-700 hover:border-emerald-400 focus:outline-none"
                            >
                              <img
                                src={buildMediaUrl(u)}
                                alt={thumbLabels[idx] || `Img ${idx + 1}`}
                                className="h-10 w-14 object-cover"
                              />
                              <span className="absolute bottom-0 inset-x-0 bg-slate-950/75 text-[8px] font-semibold text-slate-200 text-center leading-tight">
                                {thumbLabels[idx]}
                              </span>
                            </button>
                          ))}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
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
