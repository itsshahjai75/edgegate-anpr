import React, { useEffect, useRef, useState } from 'react';
import { Columns3, RotateCcw } from 'lucide-react';

export const DEFAULT_SCAN_COLUMNS = {
  timestamp: true,
  plate_flat: true,
  status_action: true,
  camera: true,
  images: true,
  vehicle_type: false,
  owner_name: false,
  confidence: false,
};

export const SCAN_COLUMN_LABELS = [
  { key: 'timestamp', label: 'Date & Time' },
  { key: 'plate_flat', label: 'Vehicle Plate & Flat' },
  { key: 'status_action', label: 'Status & Action' },
  { key: 'camera', label: 'Camera / Gate' },
  { key: 'images', label: 'Images (3-View)' },
  { key: 'vehicle_type', label: 'Vehicle Type (Optional)' },
  { key: 'owner_name', label: 'Owner Name (Optional)' },
  { key: 'confidence', label: 'Confidence % (Optional)' },
];

export function loadSavedColumns(storageKey) {
  try {
    const raw = localStorage.getItem(storageKey);
    if (!raw) return { ...DEFAULT_SCAN_COLUMNS };
    const parsed = JSON.parse(raw);
    return { ...DEFAULT_SCAN_COLUMNS, ...(parsed && typeof parsed === 'object' ? parsed : {}) };
  } catch {
    return { ...DEFAULT_SCAN_COLUMNS };
  }
}

export default function ColumnSelector({ columns, onChange, storageKey }) {
  const [open, setOpen] = useState(false);
  const boxRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const updateCols = (next) => {
    onChange(next);
    if (storageKey) {
      try {
        localStorage.setItem(storageKey, JSON.stringify(next));
      } catch {
        // ignore storage quota errors
      }
    }
  };

  const toggle = (key) => {
    const activeCount = Object.values(columns).filter(Boolean).length;
    if (columns[key] && activeCount <= 1) return; // keep at least 1 visible column
    updateCols({ ...columns, [key]: !columns[key] });
  };

  return (
    <div ref={boxRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200"
        title="Customize visible table columns"
      >
        <Columns3 className="h-3.5 w-3.5 text-emerald-400" />
        Columns ({Object.values(columns).filter(Boolean).length}/{SCAN_COLUMN_LABELS.length})
      </button>

      {open && (
        <div className="absolute right-0 mt-1.5 w-60 rounded-xl border border-slate-700 bg-slate-900 p-2.5 shadow-2xl z-30 space-y-1">
          <div className="flex items-center justify-between px-1 pb-1.5 border-b border-slate-800">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-300">
              Show Columns
            </span>
            <button
              type="button"
              onClick={() => updateCols({ ...DEFAULT_SCAN_COLUMNS })}
              className="inline-flex items-center gap-1 text-[10px] text-emerald-300 hover:underline"
            >
              <RotateCcw className="h-3 w-3" />
              Reset Compact
            </button>
          </div>
          {SCAN_COLUMN_LABELS.map((col) => (
            <label
              key={col.key}
              className="flex items-center gap-2 rounded-lg px-2 py-1 text-xs text-slate-200 hover:bg-slate-800 cursor-pointer"
            >
              <input
                type="checkbox"
                checked={!!columns[col.key]}
                onChange={() => toggle(col.key)}
                className="rounded border-slate-600 bg-slate-950 text-emerald-500"
              />
              <span>{col.label}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
