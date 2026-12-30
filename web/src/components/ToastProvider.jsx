import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from 'lucide-react';

let _nextId = 1;
let _toasts = [];
const _listeners = new Set();
const _timers = new Map();

function _emit() {
  const snapshot = [..._toasts];
  _listeners.forEach((fn) => fn(snapshot));
}

function _clearTimer(id) {
  const t = _timers.get(id);
  if (t) {
    clearTimeout(t);
    _timers.delete(id);
  }
}

function _scheduleDismiss(id, durationMs) {
  _clearTimer(id);
  if (durationMs && durationMs > 0) {
    _timers.set(
      id,
      setTimeout(() => {
        appToast.dismiss(id);
      }, durationMs)
    );
  }
}

export const appToast = {
  show({
    type = 'info',
    title = '',
    message = '',
    duration,
    progress = null,
    sticky = false,
  } = {}) {
    const id = _nextId++;
    const defaultDur =
      type === 'error'
        ? 8500
        : type === 'warning'
        ? 7000
        : type === 'pending'
        ? 45000
        : 4000;
    const effDur = sticky ? 0 : duration ?? defaultDur;
    const item = {
      id,
      type,
      title: String(title || '').trim(),
      message: String(message || '').trim(),
      progress: typeof progress === 'number' ? Math.max(0, Math.min(100, progress)) : null,
      duration: effDur,
      sticky: Boolean(sticky),
      createdAt: Date.now(),
      expiresAt: effDur > 0 ? Date.now() + effDur : null,
    };
    _toasts = [item, ..._toasts].slice(0, 5);
    _emit();
    if (!sticky && effDur > 0) {
      _scheduleDismiss(id, effDur);
    }
    return id;
  },

  update(id, { type = 'success', title = '', message, duration, progress = null, sticky = false } = {}) {
    if (!id) return this.show({ type, title, message: message || '', duration, progress, sticky });
    const exists = _toasts.some((t) => t.id === id);
    if (!exists) return this.show({ type, title, message: message || '', duration, progress, sticky });
    const defaultDur =
      type === 'error'
        ? 8500
        : type === 'warning'
        ? 7000
        : type === 'pending'
        ? 45000
        : 4000;
    const effDur = sticky ? 0 : duration ?? defaultDur;
    _toasts = _toasts.map((t) =>
      t.id === id
        ? {
            ...t,
            type,
            title: String(title || t.title).trim(),
            message: message !== undefined ? String(message || '').trim() : t.message,
            progress: typeof progress === 'number' ? Math.max(0, Math.min(100, progress)) : null,
            duration: effDur,
            sticky: Boolean(sticky),
            expiresAt: effDur > 0 ? Date.now() + effDur : null,
          }
        : t
    );
    _emit();
    if (!sticky && effDur > 0) {
      _scheduleDismiss(id, effDur);
    } else {
      _clearTimer(id);
    }
    return id;
  },

  progress(idOrNull, title, message = '', percent = 0) {
    if (idOrNull && _toasts.some((t) => t.id === idOrNull)) {
      return this.update(idOrNull, {
        type: 'pending',
        title,
        message,
        progress: percent,
        sticky: true,
      });
    }
    return this.show({
      type: 'pending',
      title,
      message,
      progress: percent,
      sticky: true,
    });
  },

  pauseTimer(id) {
    _clearTimer(id);
    _toasts = _toasts.map((t) => (t.id === id ? { ...t, paused: true } : t));
    _emit();
  },

  resumeTimer(id) {
    const target = _toasts.find((t) => t.id === id);
    if (!target || target.sticky || !target.duration) return;
    const remaining = Math.max(3000, target.expiresAt ? target.expiresAt - Date.now() : target.duration);
    _toasts = _toasts.map((t) => (t.id === id ? { ...t, paused: false, expiresAt: Date.now() + remaining } : t));
    _emit();
    _scheduleDismiss(id, remaining);
  },

  dismiss(id) {
    _clearTimer(id);
    _toasts = _toasts.filter((t) => t.id !== id);
    _emit();
  },

  pending(title, message = '') {
    return this.show({ type: 'pending', title, message, duration: 45000 });
  },

  success(title, message = '', duration = 4000) {
    return this.show({ type: 'success', title, message, duration });
  },

  error(title, message = '', duration = 8500) {
    return this.show({ type: 'error', title, message, duration });
  },

  warning(title, message = '', duration = 7000) {
    return this.show({ type: 'warning', title, message, duration });
  },

  info(title, message = '', duration = 4500) {
    return this.show({ type: 'info', title, message, duration });
  },
};

const STYLE_MAP = {
  pending: {
    box: 'border-sky-400/50 bg-slate-900/80 text-sky-100',
    bar: 'bg-sky-400',
    icon: <Loader2 className="h-4 w-4 text-sky-300 animate-spin shrink-0 mt-0.5" />,
    label: 'Working...',
  },
  success: {
    box: 'border-emerald-400/55 bg-emerald-950/80 text-emerald-50',
    bar: 'bg-emerald-400',
    icon: <CheckCircle2 className="h-4 w-4 text-emerald-300 shrink-0 mt-0.5" />,
    label: 'Success',
  },
  error: {
    box: 'border-rose-400/65 bg-rose-950/85 text-rose-50',
    bar: 'bg-rose-400',
    icon: <XCircle className="h-4 w-4 text-rose-300 shrink-0 mt-0.5" />,
    label: 'Failed',
  },
  warning: {
    box: 'border-amber-400/60 bg-amber-950/85 text-amber-50',
    bar: 'bg-amber-400',
    icon: <AlertTriangle className="h-4 w-4 text-amber-300 shrink-0 mt-0.5" />,
    label: 'Warning',
  },
  info: {
    box: 'border-slate-500/55 bg-slate-900/80 text-slate-100',
    bar: 'bg-sky-400',
    icon: <Info className="h-4 w-4 text-sky-300 shrink-0 mt-0.5" />,
    label: 'Notice',
  },
};

export function ToastViewport() {
  const [items, setItems] = useState(_toasts);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const listener = (next) => setItems(next);
    _listeners.add(listener);
    return () => {
      _listeners.delete(listener);
    };
  }, []);

  useEffect(() => {
    if (!items.length) return undefined;
    const iv = setInterval(() => setNowMs(Date.now()), 200);
    return () => clearInterval(iv);
  }, [items.length]);

  if (!items.length) return null;

  return (
    <div
      aria-live="polite"
      className="fixed top-4 right-4 z-[9999] flex flex-col gap-2 w-[calc(100vw-2rem)] max-w-sm pointer-events-none"
    >
      {items.map((item) => {
        const st = STYLE_MAP[item.type] || STYLE_MAP.info;
        const hasProgressBar = typeof item.progress === 'number';
        const remMs = item.expiresAt && !item.paused ? Math.max(0, item.expiresAt - nowMs) : 0;
        const remSec = item.expiresAt && item.type !== 'pending' ? Math.ceil(remMs / 1000) : null;
        const countdownPct =
          item.duration > 0 && item.expiresAt && !item.paused
            ? Math.max(0, Math.min(100, (remMs / item.duration) * 100))
            : 0;

        return (
          <div
            key={item.id}
            role="status"
            onMouseEnter={() => appToast.pauseTimer(item.id)}
            onMouseLeave={() => appToast.resumeTimer(item.id)}
            onClick={() => appToast.dismiss(item.id)}
            className={`pointer-events-auto cursor-pointer rounded-xl border backdrop-blur-md px-3.5 py-2.5 shadow-2xl transition-all duration-200 overflow-hidden ${st.box}`}
          >
            <div className="flex items-start gap-2.5">
              {st.icon}
              <div className="flex-1 min-w-0">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-bold leading-snug break-words">
                    {item.title || st.label}
                  </div>
                  {hasProgressBar ? (
                    <span className="font-mono text-[10px] font-bold text-sky-200 shrink-0">
                      {Math.round(item.progress)}%
                    </span>
                  ) : (
                    remSec !== null && (
                      <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-black/30 opacity-85 shrink-0">
                        {item.paused ? 'Paused' : `${remSec}s`}
                      </span>
                    )
                  )}
                </div>
                {item.message && (
                  <div className="text-[11px] opacity-90 leading-snug mt-0.5 break-words">
                    {item.message}
                  </div>
                )}
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={(e) => {
                  e.stopPropagation();
                  appToast.dismiss(item.id);
                }}
                className="text-slate-300/70 hover:text-white shrink-0"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            {hasProgressBar ? (
              <div className="mt-2 h-1.5 w-full rounded-full bg-black/40 overflow-hidden">
                <div
                  className={`h-full transition-all duration-200 rounded-full ${st.bar}`}
                  style={{ width: `${Math.max(4, Math.min(100, item.progress))}%` }}
                />
              </div>
            ) : (
              item.expiresAt &&
              item.type !== 'pending' && (
                <div className="mt-2 h-0.5 w-full rounded-full bg-black/30 overflow-hidden">
                  <div
                    className={`h-full transition-all duration-200 ${st.bar}`}
                    style={{ width: `${item.paused ? 100 : countdownPct}%` }}
                  />
                </div>
              )
            )}
          </div>
        );
      })}
    </div>
  );
}
