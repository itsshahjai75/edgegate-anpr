import React from 'react';
import { CheckCircle2, Loader2, XCircle } from 'lucide-react';

/**
 * Blocking modal dialog with live percentage bar (`10%`, `20%`, `50%`...) for upload tasks
 * that must finish before dependent user actions can proceed.
 */
export default function ProgressModal({
  open,
  title = 'Processing Upload...',
  subtitle = '',
  percent = 0,
  statusText = '',
  status = 'running', // 'running' | 'success' | 'error'
  errorDetail = '',
  onClose,
}) {
  if (!open) return null;

  const clamped = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
  const isDone = status === 'success' || status === 'error';

  return (
    <div
      className="fixed inset-0 z-[10000] bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
    >
      <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-4">
        <div className="flex items-start gap-3">
          {status === 'success' ? (
            <CheckCircle2 className="h-6 w-6 text-emerald-400 shrink-0 mt-0.5" />
          ) : status === 'error' ? (
            <XCircle className="h-6 w-6 text-rose-400 shrink-0 mt-0.5" />
          ) : (
            <Loader2 className="h-6 w-6 text-emerald-400 animate-spin shrink-0 mt-0.5" />
          )}
          <div className="min-w-0 flex-1">
            <h3 className="text-base font-bold text-white">{title}</h3>
            {subtitle && <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>}
          </div>
          <span className="font-mono text-sm font-bold text-emerald-300">{clamped}%</span>
        </div>

        <div className="space-y-1.5">
          <div className="h-3 w-full rounded-full bg-slate-800 overflow-hidden border border-slate-700">
            <div
              className={`h-full transition-all duration-300 rounded-full ${
                status === 'error'
                  ? 'bg-rose-500'
                  : status === 'success'
                  ? 'bg-emerald-500'
                  : 'bg-gradient-to-r from-emerald-500 to-sky-400'
              }`}
              style={{ width: `${clamped}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-[11px] text-slate-300">
            <span className="truncate pr-2">{statusText || 'Working...'}</span>
            <span className="shrink-0 font-mono text-slate-400">
              {status === 'running' ? 'Please wait...' : status.toUpperCase()}
            </span>
          </div>
        </div>

        {status === 'error' && errorDetail && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200 break-words">
            {errorDetail}
          </div>
        )}

        {isDone && typeof onClose === 'function' && (
          <div className="flex justify-end pt-1">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg bg-emerald-600 hover:bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-white"
            >
              Close
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
