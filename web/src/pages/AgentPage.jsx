import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  Car,
  CheckCircle2,
  Cpu,
  Database,
  Loader2,
  Play,
  RefreshCw,
  Send,
  Sparkles,
  Terminal,
} from 'lucide-react';
import api from '../api/client';
import { appToast } from '../components/ToastProvider';

const QUICK_PROMPTS = [
  'Show entry and exit count for all vehicles in last 24h',
  'How many Maruti Suzuki, Tata, Mahindra, and BMW cars are in society?',
  'Which vehicles are currently inside the society?',
  'Why are no scans appearing or are any cameras offline?',
  'Show denied or unverified scans today',
];

export default function AgentPage() {
  const [question, setQuestion] = useState('');
  const [hours, setHours] = useState(24);
  const [asking, setAsking] = useState(false);
  const [response, setResponse] = useState(null);
  const [insights, setInsights] = useState(null);
  const [mcpInfo, setMcpInfo] = useState(null);
  const [selectedTool, setSelectedTool] = useState('get_gate_ai_summary');
  const [toolArgsJson, setToolArgsJson] = useState('{"hours": 24}');
  const [toolOutput, setToolOutput] = useState(null);
  const [runningTool, setRunningTool] = useState(false);

  const loadContext = async () => {
    try {
      const [insRes, mcpRes] = await Promise.all([
        api.get('/api/agent/insights', { params: { hours } }),
        api.get('/api/mcp/tools'),
      ]);
      setInsights(insRes.data);
      setMcpInfo(mcpRes.data);
    } catch {
      // handled cleanly by interceptor
    }
  };

  useEffect(() => {
    loadContext();
  }, [hours]);

  const submitQuestion = async (promptText) => {
    const q = (promptText ?? question).trim();
    if (!q) return;
    if (promptText) setQuestion(q);
    setAsking(true);
    try {
      const res = await api.post(
        '/api/agent/ask',
        { question: q, hours },
        { silentToast: true }
      );
      setResponse(res.data);
    } catch (err) {
      appToast.error(
        'AI Agent query failed',
        err?.response?.data?.detail || err?.message || 'Unable to query local DB',
        8500
      );
    } finally {
      setAsking(false);
    }
  };

  const handleRunMcpTool = async () => {
    setRunningTool(true);
    try {
      let parsedArgs = {};
      if (toolArgsJson.trim()) {
        parsedArgs = JSON.parse(toolArgsJson);
      }
      const res = await api.post(
        '/api/mcp/call',
        { name: selectedTool, arguments: parsedArgs },
        { silentToast: true }
      );
      setToolOutput(res.data?.result || res.data);
      appToast.success('MCP Tool Executed', selectedTool);
    } catch (err) {
      appToast.error(
        'MCP Tool Error',
        err?.response?.data?.detail || err?.message || 'Check JSON arguments',
        8500
      );
    } finally {
      setRunningTool(false);
    }
  };

  const rows = Array.isArray(response?.rows) ? response.rows : [];
  const rowKeys = rows.length > 0 ? Object.keys(rows[0]).slice(0, 8) : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            <Bot className="h-5 w-5 text-emerald-400" />
            EdgeGate Local AI Agent &amp; MCP Console
          </h2>
          <p className="text-xs text-slate-400">
            100% offline/local Agentic AI querying ANPR logs, Entry/Exit counters, Car Brands/Models &amp; System Health
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200"
          >
            <option value={24}>Last 24 Hours</option>
            <option value={168}>Last 7 Days</option>
            <option value={720}>Last 30 Days</option>
            <option value={2160}>Last 90 Days</option>
          </select>
          <button
            type="button"
            onClick={loadContext}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs text-slate-200"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh AI
          </button>
        </div>
      </div>

      {/* Live AI Snapshot KPIs */}
      {insights && (
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
          <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-3">
            <div className="text-[11px] text-slate-400">Total Scans ({hours}h)</div>
            <div className="text-xl font-bold text-white mt-0.5">{insights.totals?.total_scans ?? 0}</div>
          </div>
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-3">
            <div className="text-[11px] text-emerald-300">Entries</div>
            <div className="text-xl font-bold text-emerald-300 mt-0.5">{insights.totals?.entry_scans ?? 0}</div>
          </div>
          <div className="rounded-xl border border-sky-500/30 bg-sky-950/20 p-3">
            <div className="text-[11px] text-sky-300">Exits</div>
            <div className="text-xl font-bold text-sky-300 mt-0.5">{insights.totals?.exit_scans ?? 0}</div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-3">
            <div className="text-[11px] text-slate-400">Unique Plates</div>
            <div className="text-xl font-bold text-white mt-0.5">{insights.totals?.unique_plates ?? 0}</div>
          </div>
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-3">
            <div className="text-[11px] text-amber-300">Est. Inside</div>
            <div className="text-xl font-bold text-amber-300 mt-0.5">{insights.totals?.estimated_inside ?? 0}</div>
          </div>
          <div className="rounded-xl border border-rose-500/30 bg-rose-950/20 p-3">
            <div className="text-[11px] text-rose-300">Health Alerts</div>
            <div className="text-xl font-bold text-rose-300 mt-0.5">{(insights.health_issues || []).length}</div>
          </div>
        </div>
      )}

      {/* Ask Local AI Agent */}
      <div className="rounded-2xl border border-emerald-500/35 bg-slate-900/95 p-5 space-y-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitQuestion();
          }}
          className="flex flex-wrap items-center gap-2"
        >
          <div className="relative flex-1 min-w-[240px]">
            <Sparkles className="h-4 w-4 text-emerald-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask EdgeGate AI (e.g. 'How many times did MH12AB1234 enter & exit?', 'How many Maruti vs BMW cars?', 'Why no scans?')"
              className="w-full rounded-xl border border-slate-700 bg-slate-950 pl-9 pr-3 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
            />
          </div>
          <button
            type="submit"
            disabled={asking || !question.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 px-4 py-2.5 text-xs font-bold text-slate-950"
          >
            {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
            Ask Agent
          </button>
        </form>

        <div className="flex flex-wrap gap-1.5">
          {QUICK_PROMPTS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => submitQuestion(p)}
              className="rounded-full border border-slate-700 bg-slate-800/80 hover:border-emerald-500/50 hover:text-emerald-200 px-3 py-1 text-[11px] text-slate-300 transition"
            >
              {p}
            </button>
          ))}
        </div>

        {response && (
          <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-emerald-300 uppercase tracking-wider">
                <CheckCircle2 className="h-4 w-4" />
                {response.intent}
              </span>
              {Array.isArray(response.tool_trace) && response.tool_trace.length > 0 && (
                <span className="font-mono text-[10px] text-slate-400">
                  MCP Tool Used: {response.tool_trace.map((t) => t.tool).join(' -> ')}
                </span>
              )}
            </div>
            <p className="text-sm text-white leading-relaxed">{response.answer}</p>

            {Array.isArray(response.highlights) && response.highlights.length > 0 && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {response.highlights.map((h) => (
                  <div key={h.label} className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2">
                    <div className="text-[10px] text-slate-400 uppercase">{h.label}</div>
                    <div className="text-sm font-bold text-emerald-300 mt-0.5">{h.value}</div>
                  </div>
                ))}
              </div>
            )}

            {rows.length > 0 && (
              <div className="max-h-72 overflow-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-900 text-[10px] uppercase text-slate-400 border-b border-slate-800">
                    <tr>
                      {rowKeys.map((k) => (
                        <th key={k} className="px-3 py-2 whitespace-nowrap">{k.replace(/_/g, ' ')}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {rows.map((r, idx) => (
                      <tr key={idx} className="hover:bg-slate-900/60">
                        {rowKeys.map((k) => (
                          <td key={k} className="px-3 py-1.5 text-slate-200 whitespace-nowrap font-mono text-[11px]">
                            {typeof r[k] === 'boolean' ? (r[k] ? 'YES' : 'NO') : String(r[k] ?? '-')}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Vehicle Brand Distribution & Plate Entry/Exit Tracker */}
      {insights && (
        <div className="grid lg:grid-cols-2 gap-6">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Car className="h-4 w-4 text-sky-400" />
              Same-Plate Entry &amp; Exit Counter ({hours}h)
            </h3>
            <div className="max-h-72 overflow-auto rounded-xl border border-slate-800">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-950 text-[10px] uppercase text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="px-3 py-2">Plate</th>
                    <th className="px-3 py-2">Brand / Flat</th>
                    <th className="px-3 py-2 text-center">Entries</th>
                    <th className="px-3 py-2 text-center">Exits</th>
                    <th className="px-3 py-2">State</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {(insights.plate_movements || []).length === 0 ? (
                    <tr>
                      <td colSpan={5} className="p-4 text-center text-slate-500">
                        No vehicle movements logged in this window yet.
                      </td>
                    </tr>
                  ) : (
                    insights.plate_movements.map((m) => (
                      <tr key={m.plate_number} className="hover:bg-slate-800/40">
                        <td className="px-3 py-2 font-mono font-bold text-white">{m.plate_number}</td>
                        <td className="px-3 py-2 text-slate-300">
                          <div>{m.vehicle_brand}{m.vehicle_model ? ` ${m.vehicle_model}` : ''}</div>
                          <div className="text-[10px] text-slate-400">
                            {m.flat_number ? `Flat ${m.flat_number}` : 'Visitor / Non-Member'}
                          </div>
                        </td>
                        <td className="px-3 py-2 text-center font-bold text-emerald-300">{m.entry_count}</td>
                        <td className="px-3 py-2 text-center font-bold text-sky-300">{m.exit_count}</td>
                        <td className="px-3 py-2">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              m.net_inside
                                ? 'bg-amber-500/20 text-amber-200 border border-amber-500/40'
                                : 'bg-slate-800 text-slate-300'
                            }`}
                          >
                            {m.status_badge}
                          </span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Database className="h-4 w-4 text-emerald-400" />
              Society Car Brand / Make Analytics ({hours}h)
            </h3>
            <div className="max-h-72 overflow-auto rounded-xl border border-slate-800">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-950 text-[10px] uppercase text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="px-3 py-2">Brand / Company</th>
                    <th className="px-3 py-2 text-center">Registered</th>
                    <th className="px-3 py-2 text-center">In ({hours}h)</th>
                    <th className="px-3 py-2 text-center">Out ({hours}h)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {(insights.brand_breakdown || []).map((b) => (
                    <tr key={b.brand} className="hover:bg-slate-800/40">
                      <td className="px-3 py-2 font-semibold text-white">{b.brand}</td>
                      <td className="px-3 py-2 text-center text-slate-200 font-mono">{b.registered_vehicles}</td>
                      <td className="px-3 py-2 text-center text-emerald-300 font-mono">{b.entry_scans}</td>
                      <td className="px-3 py-2 text-center text-sky-300 font-mono">{b.exit_scans}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Local MCP Server Inspector & Direct Tool Runner */}
      {mcpInfo && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Terminal className="h-4 w-4 text-emerald-400" />
                Local MCP Server ({mcpInfo.server?.name} v{mcpInfo.server?.version})
              </h3>
              <p className="text-[11px] text-slate-400">
                Stdio command: <code className="text-emerald-300">{mcpInfo.stdio_command}</code> · HTTP JSON-RPC: <code className="text-sky-300">POST /api/mcp</code>
              </p>
            </div>
            <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
              {(mcpInfo.tools || []).length} MCP Tools Ready
            </span>
          </div>

          <div className="grid md:grid-cols-3 gap-3">
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Select MCP Tool</label>
              <select
                value={selectedTool}
                onChange={(e) => setSelectedTool(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
              >
                {(mcpInfo.tools || []).map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}
                  </option>
                ))}
              </select>
              <p className="text-[11px] text-slate-400 mt-1">
                {(mcpInfo.tools || []).find((t) => t.name === selectedTool)?.description}
              </p>
            </div>
            <div>
              <label className="block text-[11px] text-slate-400 mb-1">Tool Arguments (JSON)</label>
              <textarea
                rows={3}
                value={toolArgsJson}
                onChange={(e) => setToolArgsJson(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-emerald-200"
              />
            </div>
            <div className="flex flex-col justify-between">
              <div className="text-[11px] text-slate-400 flex items-center gap-1.5">
                <Cpu className="h-3.5 w-3.5 text-sky-400" />
                Connect external AI assistants safely to live local SQLite ANPR logs via stdio or `/api/mcp`.
              </div>
              <button
                type="button"
                disabled={runningTool}
                onClick={handleRunMcpTool}
                className="mt-2 inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-500 hover:bg-sky-400 disabled:opacity-50 px-3 py-2 text-xs font-bold text-slate-950"
              >
                {runningTool ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                Execute MCP Tool
              </button>
            </div>
          </div>

          {toolOutput && (
            <pre className="max-h-64 overflow-auto rounded-xl border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-emerald-200">
              {JSON.stringify(toolOutput, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
