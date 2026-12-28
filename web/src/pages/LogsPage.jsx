import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Clock,
  Download,
  PauseCircle,
  PlayCircle,
  Power,
  RefreshCw,
  RotateCcw,
  ScrollText,
  Search,
  SlidersHorizontal,
  Square,
  Trash2,
} from 'lucide-react';
import api, {
  clearBrowserCachesAndCookies,
  formatDateTime,
  formatUptime,
} from '../api/client';
import PaginationBar from '../components/PaginationBar';

function formatLogTimestamp(raw) {
  return formatDateTime(raw);
}

function levelBadge(level) {
  const upper = String(level || 'INFO').toUpperCase();
  if (upper === 'ERROR' || upper === 'CRITICAL') {
    return 'bg-rose-500/15 text-rose-300 border-rose-500/35';
  }
  if (upper === 'WARN' || upper === 'WARNING') {
    return 'bg-amber-500/15 text-amber-300 border-amber-500/35';
  }
  return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35';
}

export default function LogsPage({ serviceStatus, onToggleService }) {
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [categories, setCategories] = useState([]);
  const [runtime, setRuntime] = useState(null);
  const [uptimeTick, setUptimeTick] = useState(0);
  const [actionBusy, setActionBusy] = useState('');
  const [actionMsg, setActionMsg] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const [source, setSource] = useState('all');
  const [category, setCategory] = useState('');
  const [level, setLevel] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [timeFrom, setTimeFrom] = useState('');
  const [timeTo, setTimeTo] = useState('');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('recent');

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const loadRuntime = useCallback(async () => {
    try {
      const res = await api.get('/api/system/runtime');
      setRuntime(res.data);
      setUptimeTick(0);
    } catch {
      // ignore transient error
    }
  }, []);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const params = {
        source,
        sort,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      };
      if (category) params.category = category;
      if (level) params.level = level;
      if (dateFrom) params.date_from = dateFrom;
      if (dateTo) params.date_to = dateTo;
      if (timeFrom) params.time_from = timeFrom;
      if (timeTo) params.time_to = timeTo;
      if (search.trim()) params.search = search.trim();

      const res = await api.get('/api/logs/system', { params });
      setItems(Array.isArray(res.data?.items) ? res.data.items : []);
      setTotal(Number(res.data?.total || 0));
      setCategories(Array.isArray(res.data?.categories) ? res.data.categories : []);
      if (res.data?.runtime) {
        setRuntime((prev) => ({ ...(prev || {}), ...res.data.runtime }));
        setUptimeTick(0);
      }
    } catch (err) {
      setError(
        err?.response?.data?.detail ||
          err?.message ||
          'Failed to load system logs.'
      );
    } finally {
      setLoading(false);
    }
  }, [source, category, level, dateFrom, dateTo, timeFrom, timeTo, search, sort, page, pageSize]);

  useEffect(() => {
    loadRuntime();
    loadLogs();
    const onSync = (e) => {
      const d = e.detail || {};
      if (['service', 'settings'].includes(d.domain) || d.event === 'cache_cleared' || d.event === 'service_status') {
        loadRuntime();
      }
    };
    window.addEventListener('edgegate:sync', onSync);
    const t = setInterval(() => setUptimeTick((v) => v + 1), 1000);
    return () => {
      window.removeEventListener('edgegate:sync', onSync);
      clearInterval(t);
    };
  }, [loadLogs, loadRuntime]);

  const handleRuntimeAction = async (kind) => {
    setActionBusy(kind);
    setActionMsg('');
    setError('');
    try {
      if (kind === 'start' || kind === 'stop' || kind === 'pause' || kind === 'resume') {
        if (onToggleService) {
          await onToggleService(kind === 'start' || kind === 'resume', '', kind);
        } else {
          await api.post('/api/system/service/toggle', { action: kind });
        }
        setActionMsg(`Service ${kind.toUpperCase()} executed.`);
        await loadRuntime();
        await loadLogs();
      } else if (kind === 'clear_cache') {
        const res = await api.post('/api/system/cache/clear');
        await clearBrowserCachesAndCookies();
        setRuntime((prev) => ({ ...(prev || {}), ...res.data }));
        setActionMsg('All runtime & browser caches cleared.');
        await loadLogs();
      } else if (kind === 'restart') {
        await api.post('/api/system/restart');
        setActionMsg('Fresh restart initiated — clearing caches & reloading...');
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
      }
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || `Action '${kind}' failed.`);
    } finally {
      setActionBusy('');
    }
  };

  const handleResetFilters = () => {
    setSource('all');
    setCategory('');
    setLevel('');
    setDateFrom('');
    setDateTo('');
    setTimeFrom('');
    setTimeTo('');
    setSearch('');
    setSort('recent');
    setPage(1);
  };

  const handleDownloadLog = async () => {
    try {
      const res = await api.get('/api/logs/system', {
        params: {
          source,
          sort,
          limit: 2000,
          offset: 0,
          ...(category ? { category } : {}),
          ...(level ? { level } : {}),
          ...(dateFrom ? { date_from: dateFrom } : {}),
          ...(dateTo ? { date_to: dateTo } : {}),
          ...(timeFrom ? { time_from: timeFrom } : {}),
          ...(timeTo ? { time_to: timeTo } : {}),
          ...(search.trim() ? { search: search.trim() } : {}),
        },
      });
      const rows = res.data?.items || [];
      const lines = rows.map(
        (r) =>
          `[${formatDateTime(r.timestamp)}] [${r.source || ''}] [${r.level || 'INFO'}] [${r.category || 'GENERAL'}]${
            r.actor ? ` [actor=${r.actor}]` : ''
          }${r.trace_id ? ` [trace=${r.trace_id}]` : ''} ${r.message || ''}`
      );
      const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `edgegate_system_logs_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.log`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err?.response?.data?.detail || err?.message || 'Unable to export logs.');
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5">
            <ScrollText className="w-6 h-6 text-emerald-400" />
            System &amp; Event Logs
          </h1>
          <p className="text-sm text-slate-400">
            Unified view of engine traces, gate/barrier commands (auto, manual, IR remote), camera watchdogs, bulk uploads, and system errors.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadLogs}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-2 text-xs font-medium text-slate-200 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={handleDownloadLog}
            className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 px-3 py-2 text-xs font-semibold text-emerald-200"
          >
            <Download className="w-3.5 h-3.5" />
            Export .log
          </button>
        </div>
      </div>

      {/* System Status & Control Card (Last Restarted, Running Time, Last Cache Cleared + Start/Stop/Pause/Restart) */}
      {(() => {
        const effState =
          serviceStatus?.service_state ||
          runtime?.service_state ||
          (serviceStatus?.service_enabled === false || runtime?.service_enabled === false ? 'PAUSED' : 'ACTIVE');
        const isActive = effState === 'ACTIVE';
        const isStopped = effState === 'STOPPED';
        const liveUptimeSecs = (Number(runtime?.uptime_seconds) || 0) + uptimeTick;

        return (
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <Power className={`h-5 w-5 ${isActive ? 'text-emerald-400' : isStopped ? 'text-rose-400' : 'text-amber-400'}`} />
                <div>
                  <div className="text-sm font-bold text-white flex items-center gap-2">
                    About EdgeGate System Runtime
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                        isActive
                          ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                          : isStopped
                            ? 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                            : 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                      }`}
                    >
                      {effState}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">
                    Control ANPR scanning service (Start / Stop, Pause / Resume, Restart) &amp; monitor uptime and cache health
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {/* Start / Stop Toggle */}
                <button
                  type="button"
                  disabled={actionBusy !== ''}
                  onClick={() => handleRuntimeAction(isStopped ? 'start' : 'stop')}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                    isStopped
                      ? 'border-emerald-500/50 bg-emerald-500 text-slate-950 hover:bg-emerald-400'
                      : 'border-rose-500/50 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25'
                  }`}
                >
                  {isStopped ? <PlayCircle className="h-3.5 w-3.5" /> : <Square className="h-3.5 w-3.5" />}
                  {isStopped ? 'Start Service' : 'Stop Service'}
                </button>

                {/* Pause / Resume Toggle */}
                <button
                  type="button"
                  disabled={actionBusy !== ''}
                  onClick={() => handleRuntimeAction(isActive ? 'pause' : 'resume')}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                    isActive
                      ? 'border-amber-500/50 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
                      : 'border-emerald-500/50 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/30'
                  }`}
                >
                  {isActive ? <PauseCircle className="h-3.5 w-3.5" /> : <PlayCircle className="h-3.5 w-3.5" />}
                  {isActive ? 'Pause' : 'Resume'}
                </button>

                {/* Restart */}
                <button
                  type="button"
                  disabled={actionBusy !== ''}
                  onClick={() => handleRuntimeAction('restart')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/50 bg-sky-500/15 hover:bg-sky-500/25 px-3 py-1.5 text-xs font-semibold text-sky-200 disabled:opacity-50"
                >
                  <RotateCcw className={`h-3.5 w-3.5 ${actionBusy === 'restart' ? 'animate-spin' : ''}`} />
                  Restart
                </button>

                {/* Clear Cache */}
                <button
                  type="button"
                  disabled={actionBusy !== ''}
                  onClick={() => handleRuntimeAction('clear_cache')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 disabled:opacity-50"
                >
                  <Trash2 className="h-3.5 w-3.5 text-amber-300" />
                  Clear Cache
                </button>
              </div>
            </div>

            {actionMsg && (
              <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs text-emerald-200">
                {actionMsg}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Activity className="h-3.5 w-3.5 text-emerald-400" />
                  Running Time (Uptime)
                </div>
                <div className="mt-1 font-mono text-sm font-bold text-white">
                  {formatUptime(liveUptimeSecs)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <RotateCcw className="h-3.5 w-3.5 text-sky-400" />
                  Last Restarted
                </div>
                <div className="mt-1 font-mono text-xs font-semibold text-sky-200">
                  {formatDateTime(runtime?.last_restarted_at || runtime?.last_restart_at)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Trash2 className="h-3.5 w-3.5 text-amber-400" />
                  Last Cache Cleared
                </div>
                <div className="mt-1 font-mono text-xs font-semibold text-amber-200">
                  {formatDateTime(runtime?.last_cache_cleared_at)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3">
                <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                  <Clock className="h-3.5 w-3.5 text-emerald-400" />
                  Next Scheduled Restart ({runtime?.auto_restart_hours || 1}h)
                </div>
                <div className="mt-1 font-mono text-xs font-semibold text-emerald-200">
                  {runtime?.next_restart_at ? formatDateTime(runtime.next_restart_at) : 'Manual Only'}
                </div>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Filters */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <SlidersHorizontal className="w-3.5 h-3.5 text-emerald-400" />
            Filter &amp; Sort Logs
          </div>
          <button
            type="button"
            onClick={handleResetFilters}
            className="text-xs text-slate-400 hover:text-white underline"
          >
            Reset All
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-8 gap-2.5">
          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Source</label>
            <select
              value={source}
              onChange={(e) => {
                setSource(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            >
              <option value="all">All Sources</option>
              <option value="audit">Audit Events (DB)</option>
              <option value="trace">Engine Trace File</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Category</label>
            <select
              value={category}
              onChange={(e) => {
                setCategory(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            >
              <option value="">All Categories</option>
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Level</label>
            <select
              value={level}
              onChange={(e) => {
                setLevel(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            >
              <option value="">All Levels</option>
              <option value="INFO">INFO</option>
              <option value="WARN">WARN</option>
              <option value="ERROR">ERROR</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Date From</label>
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Date To</label>
            <input
              type="date"
              value={dateTo}
              onChange={(e) => {
                setDateTo(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Time From</label>
            <input
              type="time"
              value={timeFrom}
              onChange={(e) => {
                setTimeFrom(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Time To</label>
            <input
              type="time"
              value={timeTo}
              onChange={(e) => {
                setTimeTo(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            />
          </div>

          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Sort Order</label>
            <select
              value={sort}
              onChange={(e) => {
                setSort(e.target.value);
                setPage(1);
              }}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white"
            >
              <option value="recent">Newest First</option>
              <option value="oldest">Oldest First</option>
            </select>
          </div>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search message, plate, trace ID, camera, actor, or error details..."
            className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-9 pr-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      {/* Dual-scroll bounded table + pagination */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
        <div className="max-h-[65vh] overflow-auto">
          <table className="w-full min-w-[960px] text-left border-collapse text-xs">
            <thead className="sticky top-0 z-10 bg-slate-950 text-slate-400 uppercase tracking-wider border-b border-slate-800">
              <tr>
                <th className="py-3 px-4 whitespace-nowrap">Timestamp</th>
                <th className="py-3 px-3 whitespace-nowrap">Source</th>
                <th className="py-3 px-3 whitespace-nowrap">Level</th>
                <th className="py-3 px-3 whitespace-nowrap">Category</th>
                <th className="py-3 px-3 whitespace-nowrap">Actor / Trace</th>
                <th className="py-3 px-4">Message &amp; Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-10 text-center text-slate-500">
                    {loading ? 'Loading system logs...' : 'No logs match the selected filters.'}
                  </td>
                </tr>
              ) : (
                items.map((row) => (
                  <tr key={row.id} className="hover:bg-slate-800/40 align-top">
                    <td className="py-2.5 px-4 font-mono text-slate-200 whitespace-nowrap">
                      {formatLogTimestamp(row.timestamp)}
                    </td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span
                        className={`inline-flex rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          row.source === 'audit'
                            ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                            : 'bg-violet-500/15 text-violet-300 border-violet-500/30'
                        }`}
                      >
                        {row.source}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span
                        className={`inline-flex rounded-md border px-2 py-0.5 text-[10px] font-semibold ${levelBadge(
                          row.level
                        )}`}
                      >
                        {row.level || 'INFO'}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-slate-300 whitespace-nowrap">
                      {row.category || 'GENERAL'}
                    </td>
                    <td className="py-2.5 px-3 text-slate-400 whitespace-nowrap">
                      <div>{row.actor || '—'}</div>
                      {row.trace_id && (
                        <div className="text-[10px] font-mono text-slate-500">{row.trace_id}</div>
                      )}
                    </td>
                    <td className="py-2.5 px-4 text-slate-200 break-words min-w-[340px]">
                      {row.message}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <PaginationBar
          page={page}
          pageSize={pageSize}
          total={total}
          onPageChange={setPage}
          onPageSizeChange={(sz) => {
            setPageSize(sz);
            setPage(1);
          }}
          itemLabel="log entries"
        />
      </div>
    </div>
  );
}
