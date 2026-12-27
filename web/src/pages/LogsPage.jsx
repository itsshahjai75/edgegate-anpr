import React, { useCallback, useEffect, useState } from 'react';
import {
  Download,
  RefreshCw,
  ScrollText,
  Search,
  SlidersHorizontal,
} from 'lucide-react';
import api, { parseUtcDate } from '../api/client';
import PaginationBar from '../components/PaginationBar';

function formatLogTimestamp(raw) {
  if (!raw) return '—';
  const d = parseUtcDate(raw);
  if (Number.isNaN(d.getTime())) return String(raw);
  return d.toLocaleString(undefined, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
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

export default function LogsPage() {
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [categories, setCategories] = useState([]);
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
  const [sort, setSort] = useState('desc');

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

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
    loadLogs();
  }, [loadLogs]);

  const handleResetFilters = () => {
    setSource('all');
    setCategory('');
    setLevel('');
    setDateFrom('');
    setDateTo('');
    setTimeFrom('');
    setTimeTo('');
    setSearch('');
    setSort('desc');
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
          `[${r.timestamp || ''}] [${r.source || ''}] [${r.level || 'INFO'}] [${r.category || 'GENERAL'}]${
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
              <option value="desc">Newest First</option>
              <option value="asc">Oldest First</option>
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
