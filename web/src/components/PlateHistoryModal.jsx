import React, { useEffect, useState } from 'react';
import {
  ArrowDownLeft,
  ArrowUpRight,
  Clock,
  ShieldCheck,
  ShieldX,
  UserPlus,
  X,
} from 'lucide-react';
import api, { buildMediaUrl, parseUtcDate } from '../api/client';

export function getAccuracyBorderClass(confidence) {
  const pct = (Number(confidence) || 0) * 100;
  if (pct > 80) {
    return 'border-2 border-emerald-400 bg-emerald-500/15 text-emerald-200';
  }
  if (pct >= 50) {
    return 'border-2 border-amber-400 bg-amber-500/15 text-amber-200';
  }
  return 'border-2 border-rose-500 bg-rose-500/15 text-rose-200';
}

export default function PlateHistoryModal({ plateText, onClose, onMapResident }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!plateText) return;
    let cancelled = false;
    setLoading(true);
    setError('');
    api
      .get(`/api/scans/plate/${encodeURIComponent(plateText)}/history`)
      .then((res) => {
        if (!cancelled) setData(res.data);
      })
      .catch((err) => {
        if (!cancelled) setError(err.response?.data?.detail || 'Failed to load 90-day history');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [plateText]);

  if (!plateText) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-4xl max-h-[90vh] rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl flex flex-col overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="font-mono text-lg font-bold tracking-wider px-3 py-1 rounded-lg border-2 border-emerald-400 bg-emerald-500/10 text-white">
                {plateText}
              </span>
              <span className="text-xs text-slate-400">90-Day Unique Plate Identity History</span>
            </div>
            {data?.resident ? (
              <p className="text-xs text-emerald-300 mt-1.5">
                Resident: <span className="font-semibold">{data.resident.name}</span> · Flat{' '}
                <span className="font-semibold">{data.resident.flat_number}</span> · Mobile{' '}
                {data.resident.mobile_number}
                {data.resident.email ? ` · ${data.resident.email}` : ''}
              </p>
            ) : data && !data.is_registered_member ? (
              <div className="flex items-center gap-2 mt-1.5">
                <span className="text-xs text-amber-300">Unregistered / Non-Member Vehicle</span>
                {onMapResident && (
                  <button
                    type="button"
                    onClick={() => onMapResident(plateText)}
                    className="inline-flex items-center gap-1 rounded-md bg-emerald-500 hover:bg-emerald-400 px-2.5 py-0.5 text-[11px] font-semibold text-slate-950"
                  >
                    <UserPlus className="h-3 w-3" />
                    Map to Resident
                  </button>
                )}
              </div>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="p-5 overflow-y-auto space-y-4">
          {loading ? (
            <div className="py-12 text-center text-sm text-slate-400">Loading 90-day identity log...</div>
          ) : error ? (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200">
              {error}
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                  <div className="text-[11px] text-slate-400">Total Logs (90d)</div>
                  <div className="text-xl font-bold text-white">{data.total_events}</div>
                </div>
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3">
                  <div className="text-[11px] text-emerald-300">Verified (&ge;50%)</div>
                  <div className="text-xl font-bold text-emerald-200">{data.verified_count}</div>
                </div>
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
                  <div className="text-[11px] text-rose-300">Unverified (&lt;50%)</div>
                  <div className="text-xl font-bold text-rose-200">{data.unverified_count}</div>
                </div>
                <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3">
                  <div className="text-[11px] text-sky-300">Entries</div>
                  <div className="text-xl font-bold text-sky-200">{data.entry_count}</div>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
                  <div className="text-[11px] text-amber-300">Exits</div>
                  <div className="text-xl font-bold text-amber-200">{data.exit_count}</div>
                </div>
              </div>

              <div className="space-y-3">
                {(data.history || []).map((item) => {
                  const pct = Math.round((item.confidence || 0) * 100);
                  const isExit = item.camera_type === 'EXIT';
                  return (
                    <div
                      key={item.id}
                      className="rounded-xl border border-slate-800 bg-slate-950/90 p-3 flex flex-col sm:flex-row gap-3 justify-between"
                    >
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-bold ${
                              isExit
                                ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                                : 'bg-sky-500/20 text-sky-300 border border-sky-500/40'
                            }`}
                          >
                            {isExit ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownLeft className="h-3 w-3" />}
                            {isExit ? 'EXIT' : 'ENTRY'}
                          </span>
                          <span
                            className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                              item.is_verified
                                ? 'bg-emerald-500/15 text-emerald-300'
                                : 'bg-rose-500/15 text-rose-300'
                            }`}
                          >
                            {item.is_verified ? <ShieldCheck className="h-3 w-3" /> : <ShieldX className="h-3 w-3" />}
                            {item.is_verified ? 'Verified' : 'Unverified'} ({pct}%)
                          </span>
                          <span className="inline-flex items-center gap-1 text-[11px] text-slate-400">
                            <Clock className="h-3 w-3" />
                            {(item.response_time_ms / 1000).toFixed(2)}s
                          </span>
                          <span className="text-xs text-slate-300 font-medium">{item.camera_name}</span>
                        </div>
                        <div className="text-xs text-slate-400">
                          {parseUtcDate(item.timestamp).toLocaleString()} · Status: {item.scan_status} · Barrier:{' '}
                          <span className="text-slate-200 font-semibold">{item.barrier_action}</span>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {(item.snapshot_urls || []).slice(0, 3).map((url, idx) => (
                          <a
                            key={idx}
                            href={buildMediaUrl(url)}
                            target="_blank"
                            rel="noreferrer"
                            title={`Angle ${idx + 1}`}
                          >
                            <img
                              src={buildMediaUrl(url)}
                              alt={`Angle ${idx + 1}`}
                              className="h-12 w-16 rounded border border-slate-700 object-cover hover:border-emerald-400"
                            />
                          </a>
                        ))}
                        {item.plate_crop_url && (
                          <a href={buildMediaUrl(item.plate_crop_url)} target="_blank" rel="noreferrer">
                            <img
                              src={buildMediaUrl(item.plate_crop_url)}
                              alt="Plate Crop"
                              className={`h-12 w-20 rounded object-cover ${getAccuracyBorderClass(item.confidence)}`}
                            />
                          </a>
                        )}
                      </div>
                    </div>
                  );
                })}
                {(data.history || []).length === 0 && (
                  <p className="text-sm text-slate-500 text-center py-6">No events recorded in the last 90 days.</p>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
