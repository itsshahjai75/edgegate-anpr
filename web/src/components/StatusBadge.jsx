import React from 'react';

const STYLES = {
  OPEN: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  OPENING: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  CLOSING: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  CLOSED: 'bg-slate-700/40 text-slate-300 border-slate-600/50',
  ERROR: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
  ONLINE: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  PAUSED: 'bg-sky-500/15 text-sky-300 border-sky-500/40',
  SERVICE_PAUSED: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  OFFLINE: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
  RECONNECTING: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  AUTHORIZED_PLATE: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  AUTHORIZED_LOGO: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/40',
  PENDING_GUARD_CONFIRM: 'bg-amber-500/20 text-amber-200 border-amber-500/50',
  REVERSE_UNVERIFIED: 'bg-orange-500/20 text-orange-200 border-orange-500/50',
  IR_REMOTE: 'bg-purple-500/20 text-purple-200 border-purple-500/50',
  MANUAL_OPEN: 'bg-orange-500/20 text-orange-200 border-orange-500/50',
  REVERSE_LOG: 'bg-orange-500/20 text-orange-200 border-orange-500/50',
  GUARD_CONFIRMED: 'bg-sky-500/20 text-sky-200 border-sky-500/50',
  AUTO_ANPR: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  DENIED: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
  NO_BARRIER: 'bg-slate-800/80 text-slate-300 border-slate-600/60',
  MONITOR_ONLY: 'bg-sky-500/15 text-sky-300 border-sky-500/40',
  NONE: 'bg-slate-800/80 text-slate-300 border-slate-600/60',
  SCANNING: 'bg-sky-500/15 text-sky-300 border-sky-500/40',
  COOLDOWN: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
};

export default function StatusBadge({ value, title = '', className = '' }) {
  const key = (value || 'UNKNOWN').toUpperCase();
  const style = STYLES[key] || 'bg-slate-700/40 text-slate-300 border-slate-600/50';
  return (
    <span
      title={title || undefined}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold leading-tight tracking-wide whitespace-nowrap ${
        title ? 'cursor-help' : ''
      } ${style} ${className}`}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current shrink-0" />
      {key.replaceAll('_', ' ')}
    </span>
  );
}
