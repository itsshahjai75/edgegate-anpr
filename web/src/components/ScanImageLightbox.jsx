import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, X } from 'lucide-react';
import { buildMediaUrl, parseUtcDate } from '../api/client';
import { getAccuracyBorderClass } from './PlateHistoryModal';

const SLOTS = [
  { key: 'main', label: '1. Main View' },
  { key: 'marked', label: '2. Marked Plate & Status' },
  { key: 'plate', label: '3. Pure Plate' },
];

export default function ScanImageLightbox({ scan, initialIndex = 0, onClose }) {
  const [activeIdx, setActiveIdx] = useState(initialIndex);

  useEffect(() => {
    setActiveIdx(initialIndex);
  }, [scan, initialIndex]);

  useEffect(() => {
    if (!scan) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
      if (e.key === 'ArrowRight') setActiveIdx((i) => (i + 1) % 3);
      if (e.key === 'ArrowLeft') setActiveIdx((i) => (i + 2) % 3);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [scan, onClose]);

  if (!scan) return null;

  const urls =
    scan.snapshot_urls && scan.snapshot_urls.length
      ? scan.snapshot_urls
      : [scan.snapshot_url, scan.snapshot_url, scan.plate_crop_url || scan.snapshot_url].filter(Boolean);

  const safeIdx = Math.min(activeIdx, Math.max(0, urls.length - 1));
  const currentUrl = urls[safeIdx];
  const confPct = Math.round((scan.confidence || 0) * 100);

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 bg-slate-950/85 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-4xl rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl overflow-hidden"
      >
        <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <span
              className={`font-mono font-bold px-2.5 py-0.5 rounded ${getAccuracyBorderClass(
                scan.confidence
              )}`}
            >
              {scan.detected_text || 'UNREADABLE'}
            </span>
            <span
              className={`rounded-full px-2.5 py-0.5 font-bold ${
                scan.is_verified
                  ? 'bg-emerald-500/20 text-emerald-300'
                  : 'bg-rose-500/20 text-rose-300'
              }`}
            >
              {scan.is_verified ? 'VERIFIED' : 'NOT_VERIFIED'} ({confPct}%)
            </span>
            <span className="text-slate-300">
              Owner: <strong className="text-white">{scan.member_name || 'Non-Member'}</strong>
              {scan.flat_number ? ` · Flat ${scan.flat_number}` : ''}
            </span>
            <span className="text-slate-400">
              · {scan.camera_name} ({scan.camera_type || 'ENTRY'}) ·{' '}
              {scan.timestamp ? parseUtcDate(scan.timestamp).toLocaleString() : ''}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 p-1.5 text-slate-300"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="px-4 py-2 bg-slate-950/60 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {SLOTS.map((slot, idx) =>
              urls[idx] ? (
                <button
                  key={slot.key}
                  type="button"
                  onClick={() => setActiveIdx(idx)}
                  className={`rounded-lg px-3 py-1 text-xs font-semibold transition ${
                    safeIdx === idx
                      ? 'bg-emerald-500 text-slate-950'
                      : 'border border-slate-700 bg-slate-800 text-slate-300 hover:text-white'
                  }`}
                >
                  {slot.label}
                </button>
              ) : null
            )}
          </div>
          {urls.length > 1 && (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setActiveIdx((i) => (i - 1 + urls.length) % urls.length)}
                className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 p-1 text-slate-200"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setActiveIdx((i) => (i + 1) % urls.length)}
                className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 p-1 text-slate-200"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>

        <div className="bg-slate-950 p-4 flex items-center justify-center min-h-[340px] max-h-[72vh]">
          {currentUrl ? (
            <img
              src={buildMediaUrl(currentUrl)}
              alt={SLOTS[safeIdx]?.label || 'Scan Capture'}
              className="max-h-[65vh] max-w-full rounded-lg border border-slate-800 object-contain"
            />
          ) : (
            <span className="text-xs text-slate-500">Image unavailable</span>
          )}
        </div>
      </div>
    </div>
  );
}
