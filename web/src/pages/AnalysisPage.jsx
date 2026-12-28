import React, { useEffect, useState } from 'react';
import {
  BarChart3,
  Clock,
  Download,
  FileSpreadsheet,
  FileText,
  Filter,
  HardDrive,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-react';
import api, { buildMediaUrl, downloadAuthenticatedFile, formatDatePart, formatTimePart, parseUtcDate } from '../api/client';
import ColumnSelector, { loadSavedColumns } from '../components/ColumnSelector';
import PaginationBar from '../components/PaginationBar';
import PlateHistoryModal, { getAccuracyBorderClass } from '../components/PlateHistoryModal';
import ScanImageLightbox from '../components/ScanImageLightbox';
import StatusBadge from '../components/StatusBadge';

export default function AnalysisPage() {
  const [filters, setFilters] = useState({
    search: '',
    plate: '',
    flat: '',
    member: '',
    status: 'all',
    trigger_tag: 'all',
    vehicle_type: 'all',
    vehicle_brand: 'all',
    camera_type: '',
    date_from: '',
    date_to: '',
    time_from: '',
    time_to: '',
    sort: 'recent',
  });
  const [items, setItems] = useState([]);
  const [summary, setSummary] = useState(null);
  const [retentionInfo, setRetentionInfo] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);
  const [deleting, setDeleting] = useState(false);
  const [exporting, setExporting] = useState('');
  const [actionMsg, setActionMsg] = useState('');
  const [actionErr, setActionErr] = useState('');
  const [loading, setLoading] = useState(true);
  const [selectedPlate, setSelectedPlate] = useState(null);
  const [lightboxState, setLightboxState] = useState({ scan: null, index: 0 });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [cols, setCols] = useState(() => loadSavedColumns('edgegate_analysis_cols_v1'));

  const buildParams = () => {
    const p = {};
    Object.entries(filters).forEach(([k, v]) => {
      if (v && v !== 'all') p[k] = v;
    });
    return p;
  };

  const fetchAnalysis = async () => {
    setLoading(true);
    try {
      const [res, retRes] = await Promise.all([
        api.get('/api/analysis/logs', { params: buildParams() }),
        api.get('/api/system/retention').catch(() => null),
      ]);
      setItems(res.data.items || []);
      setSummary(res.data.summary || null);
      if (retRes?.data) setRetentionInfo(retRes.data);
      setSelectedIds([]);
      setPage(1);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchAnalysis();
    const onSync = (e) => {
      const d = e.detail || {};
      if (['scans', 'vehicles', 'residents', 'cameras'].includes(d.domain)) {
        fetchAnalysis();
      }
    };
    window.addEventListener('edgegate:sync', onSync);
    return () => window.removeEventListener('edgegate:sync', onSync);
  }, [filters.sort, filters.status, filters.trigger_tag, filters.vehicle_type, filters.vehicle_brand, filters.camera_type]);

  const handleExport = async (kind, exportAll = false) => {
    setActionErr('');
    setActionMsg('');
    setExporting(`${kind}-${exportAll ? 'all' : 'filt'}`);
    try {
      const ext = kind === 'excel' ? 'xlsx' : 'pdf';
      const params = exportAll ? { sort: filters.sort || 'recent' } : buildParams();
      await downloadAuthenticatedFile(
        `/api/analysis/export/${kind}`,
        `EdgeGate_ANPR_${exportAll ? 'All_Logs' : 'Filtered_Report'}.${ext}`,
        params
      );
      setActionMsg(
        `Downloaded ${exportAll ? 'ALL records' : 'filtered'} ${kind.toUpperCase()} report.`
      );
    } catch (err) {
      setActionErr(err.response?.data?.detail || err.message || `Failed to export ${kind.toUpperCase()} report.`);
    } finally {
      setExporting('');
    }
  };

  const toggleSelectRow = (id) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const allVisibleSelected = items.length > 0 && selectedIds.length === items.length;
  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(items.map((r) => r.id));
    }
  };

  const handleDeleteSingle = async (row) => {
    if (!window.confirm(`Delete scan log #${row.id} (${row.detected_text || 'UNREADABLE'}) and its 4 saved images?`)) {
      return;
    }
    setDeleting(true);
    setActionErr('');
    try {
      const res = await api.delete(`/api/scans/${row.id}`);
      setActionMsg(`Deleted 1 log and ${res.data.deleted_files || 0} snapshot images.`);
      await fetchAnalysis();
    } catch (err) {
      setActionErr(err.response?.data?.detail || 'Failed to delete log.');
    } finally {
      setDeleting(false);
    }
  };

  const handleDeleteSelected = async () => {
    if (selectedIds.length === 0) return;
    if (!window.confirm(`Permanently delete ${selectedIds.length} selected scan log(s) and their local snapshot images?`)) {
      return;
    }
    setDeleting(true);
    setActionErr('');
    try {
      const res = await api.post('/api/scans/bulk-delete', { scan_ids: selectedIds });
      setActionMsg(
        `Deleted ${res.data.deleted_scans || 0} selected logs and ${res.data.deleted_files || 0} snapshot images.`
      );
      await fetchAnalysis();
    } catch (err) {
      setActionErr(err.response?.data?.detail || 'Failed to bulk delete selected logs.');
    } finally {
      setDeleting(false);
    }
  };

  const handleDeleteAllFiltered = async () => {
    const count = summary?.total ?? items.length;
    if (!count) return;
    if (
      !window.confirm(
        `Permanently delete ALL ${count} scan log(s) matching current filters (and all their saved snapshot JPEGs)? This cannot be undone.`
      )
    ) {
      return;
    }
    setDeleting(true);
    setActionErr('');
    try {
      const res = await api.post('/api/analysis/delete-filtered', null, {
        params: buildParams(),
      });
      setActionMsg(
        `Purged ${res.data.deleted_scans || 0} filtered logs and ${res.data.deleted_files || 0} images from storage.`
      );
      await fetchAnalysis();
    } catch (err) {
      setActionErr(err.response?.data?.detail || 'Failed to delete filtered logs.');
    } finally {
      setDeleting(false);
    }
  };

  const resetFilters = () => {
    setFilters({
      search: '',
      plate: '',
      flat: '',
      member: '',
      status: 'all',
      trigger_tag: 'all',
      vehicle_type: 'all',
      vehicle_brand: 'all',
      camera_type: '',
      date_from: '',
      date_to: '',
      time_from: '',
      time_to: '',
      sort: 'recent',
    });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            <BarChart3 className="h-5 w-5 text-emerald-400" />
            ANPR Analysis, Storage &amp; Reports ({retentionInfo?.retention_days || 30}-Day Loop)
          </h2>
          <p className="text-xs text-slate-400">
            Filter by Plate, Flat, Member, Verified/Unverified, Date/Time, Entry/Exit &amp; Export or Cleanup Storage
          </p>
          {retentionInfo && (
            <p className="text-[11px] text-sky-300 mt-1 flex items-center gap-1.5">
              <HardDrive className="h-3.5 w-3.5" />
              Storage Used: <strong>{retentionInfo.snapshot_storage_mb} MB</strong> ({retentionInfo.snapshot_file_count} images) · Auto-delete after {retentionInfo.retention_days} days
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ColumnSelector
            columns={cols}
            onChange={setCols}
            storageKey="edgegate_analysis_cols_v1"
          />
          <button
            type="button"
            disabled={exporting !== ''}
            onClick={() => handleExport('excel', false)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-60 px-3 py-2 text-xs font-semibold text-slate-950"
          >
            <FileSpreadsheet className="h-4 w-4" />
            {exporting === 'excel-filt' ? 'Preparing...' : 'Export Filtered (.xlsx)'}
          </button>
          <button
            type="button"
            disabled={exporting !== ''}
            onClick={() => handleExport('pdf', false)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 disabled:opacity-60 px-3 py-2 text-xs font-semibold text-sky-200"
          >
            <FileText className="h-4 w-4" />
            {exporting === 'pdf-filt' ? 'Preparing...' : 'Export Filtered (.pdf)'}
          </button>
          <button
            type="button"
            disabled={exporting !== ''}
            onClick={() => handleExport('excel', true)}
            title="Export all logs without filters"
            className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/35 bg-slate-900 hover:bg-slate-800 disabled:opacity-60 px-2.5 py-2 text-xs font-medium text-emerald-300"
          >
            <Download className="h-3.5 w-3.5" />
            All .xlsx
          </button>
          <button
            type="button"
            disabled={exporting !== ''}
            onClick={() => handleExport('pdf', true)}
            title="Export all logs to PDF without filters"
            className="inline-flex items-center gap-1 rounded-lg border border-sky-500/35 bg-slate-900 hover:bg-slate-800 disabled:opacity-60 px-2.5 py-2 text-xs font-medium text-sky-300"
          >
            <Download className="h-3.5 w-3.5" />
            All .pdf
          </button>
          {selectedIds.length > 0 && (
            <button
              type="button"
              disabled={deleting}
              onClick={handleDeleteSelected}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/50 bg-rose-500/20 hover:bg-rose-500/30 disabled:opacity-50 px-3.5 py-2 text-xs font-semibold text-rose-200"
            >
              <Trash2 className="h-4 w-4" />
              Delete Selected ({selectedIds.length})
            </button>
          )}
          <button
            type="button"
            disabled={deleting || items.length === 0}
            onClick={handleDeleteAllFiltered}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-950/60 hover:bg-rose-900/60 disabled:opacity-40 px-3.5 py-2 text-xs font-semibold text-rose-200"
          >
            <Trash2 className="h-4 w-4" />
            Delete All Filtered
          </button>
        </div>
      </div>

      {actionMsg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-200">
          {actionMsg}
        </div>
      )}
      {actionErr && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {actionErr}
        </div>
      )}

      {/* 1-Click Guard Tag Filter Bar */}
      <div className="flex flex-wrap items-center gap-2">
        {[
          { id: 'all', label: 'All Logs' },
          { id: 'all_reverse', label: 'All Reverse / Manual / Guard' },
          { id: 'ir_remote', label: 'IR Remote Open' },
          { id: 'manual_open', label: 'Manual Open' },
          { id: 'reverse_unverified', label: 'Reverse Unverified' },
          { id: 'guard_confirmed', label: 'Guard Confirmed' },
          { id: 'auto_anpr', label: 'Auto ANPR' },
          { id: 'denied', label: 'Denied / Unread' },
        ].map((chip) => (
          <button
            key={chip.id}
            type="button"
            onClick={() => setFilters({ ...filters, trigger_tag: chip.id })}
            className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
              filters.trigger_tag === chip.id
                ? 'border-emerald-400 bg-emerald-500/20 text-emerald-200'
                : 'border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500'
            }`}
          >
            {chip.label}
          </button>
        ))}
      </div>

      {/* Filters Panel */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4 space-y-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="relative">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Quick search (plate, name, flat)..."
              value={filters.search}
              onChange={(e) => setFilters({ ...filters, search: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-9 pr-3 py-2 text-xs text-white"
            />
          </div>
          <input
            type="text"
            placeholder="Plate Number (e.g. MH12AB1234)"
            value={filters.plate}
            onChange={(e) => setFilters({ ...filters, plate: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          />
          <input
            type="text"
            placeholder="Flat Number (e.g. A-101)"
            value={filters.flat}
            onChange={(e) => setFilters({ ...filters, flat: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          />
          <input
            type="text"
            placeholder="Member Name"
            value={filters.member}
            onChange={(e) => setFilters({ ...filters, member: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          />
          <select
            value={filters.status}
            onChange={(e) => setFilters({ ...filters, status: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          >
            <option value="all">All Statuses</option>
            <option value="verified">Verified (&ge;50%)</option>
            <option value="unverified">Unverified (&lt;50%)</option>
            <option value="green">Green Tier (&gt;80%)</option>
            <option value="yellow">Yellow Tier (50-80%)</option>
            <option value="red">Red Tier (&lt;50%)</option>
            <option value="pending_confirm">Pending Guard Confirm</option>
            <option value="reverse">All Reverse / IR / Manual Logs</option>
            <option value="ir_remote">IR Remote Open Only</option>
            <option value="manual_open">Manual Open Only</option>
            <option value="reverse_unverified">Reverse Unverified Only</option>
            <option value="guard_confirmed">Guard Confirmed Only</option>
          </select>
          <select
            value={filters.vehicle_type}
            onChange={(e) => setFilters({ ...filters, vehicle_type: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          >
            <option value="all">All Vehicle Types (2W / 3W / 4W)</option>
            <option value="2-Wheeler">2-Wheeler (Bike / Scooter)</option>
            <option value="3-Wheeler">3-Wheeler (Auto / E-Rickshaw)</option>
            <option value="4-Wheeler">4-Wheeler (Car / SUV)</option>
            <option value="Heavy Vehicle">Heavy Vehicle (Truck / Bus)</option>
          </select>
          <select
            value={filters.vehicle_brand}
            onChange={(e) => setFilters({ ...filters, vehicle_brand: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          >
            <option value="all">All Car Brands / Logos</option>
            <option value="Maruti Suzuki">Maruti Suzuki</option>
            <option value="Tata">Tata</option>
            <option value="Hyundai">Hyundai</option>
            <option value="Mahindra">Mahindra</option>
            <option value="Kia">Kia</option>
            <option value="Toyota">Toyota</option>
            <option value="Honda">Honda</option>
            <option value="BMW">BMW</option>
            <option value="Mercedes-Benz">Mercedes-Benz</option>
            <option value="Audi">Audi</option>
            <option value="MG">MG</option>
            <option value="Skoda">Skoda</option>
            <option value="Volkswagen">Volkswagen</option>
            <option value="Renault">Renault</option>
            <option value="Nissan">Nissan</option>
            <option value="Ford">Ford</option>
            <option value="Jeep">Jeep</option>
            <option value="BYD">BYD</option>
            <option value="Unknown">Unidentified Brand</option>
          </select>
          <select
            value={filters.camera_type}
            onChange={(e) => setFilters({ ...filters, camera_type: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          >
            <option value="">All Gates (Entry &amp; Exit)</option>
            <option value="ENTRY">ENTRY Cameras Only</option>
            <option value="EXIT">EXIT Cameras Only</option>
          </select>
          <select
            value={filters.sort}
            onChange={(e) => setFilters({ ...filters, sort: e.target.value })}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
          >
            <option value="recent">Sort: Most Recent First</option>
            <option value="oldest">Sort: Oldest First</option>
            <option value="member_asc">Member Name: A to Z</option>
            <option value="member_desc">Member Name: Z to A</option>
            <option value="flat_asc">Flat: A to Z</option>
            <option value="flat_desc">Flat: Z to A</option>
            <option value="accuracy_desc">Highest Accuracy</option>
            <option value="response_asc">Fastest Response Time</option>
          </select>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={fetchAnalysis}
              className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3 py-2 text-xs font-semibold text-slate-950"
            >
              <Filter className="h-3.5 w-3.5" />
              Apply
            </button>
            <button
              type="button"
              onClick={resetFilters}
              className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-2 text-xs text-slate-200"
            >
              Reset
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-1">
          <div>
            <label className="block text-[10px] text-slate-400 mb-1">Date From</label>
            <input
              type="date"
              value={filters.date_from}
              onChange={(e) => setFilters({ ...filters, date_from: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
          </div>
          <div>
            <label className="block text-[10px] text-slate-400 mb-1">Date To</label>
            <input
              type="date"
              value={filters.date_to}
              onChange={(e) => setFilters({ ...filters, date_to: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
          </div>
          <div>
            <label className="block text-[10px] text-slate-400 mb-1">Time From (HH:MM)</label>
            <input
              type="time"
              value={filters.time_from}
              onChange={(e) => setFilters({ ...filters, time_from: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
          </div>
          <div>
            <label className="block text-[10px] text-slate-400 mb-1">Time To (HH:MM)</label>
            <input
              type="time"
              value={filters.time_to}
              onChange={(e) => setFilters({ ...filters, time_to: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
            />
          </div>
        </div>
      </div>

      {/* KPI & Camera Breakdown */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
            <div className="text-[11px] text-slate-400">Matched Records</div>
            <div className="text-xl font-bold text-white">{summary.total}</div>
          </div>
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3">
            <div className="text-[11px] text-emerald-300">Verified</div>
            <div className="text-xl font-bold text-emerald-200">{summary.verified}</div>
          </div>
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
            <div className="text-[11px] text-rose-300">Unverified</div>
            <div className="text-xl font-bold text-rose-200">{summary.unverified}</div>
          </div>
          <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3">
            <div className="text-[11px] text-sky-300">Entry / Exit</div>
            <div className="text-xl font-bold text-sky-200">
              {summary.entry_count} / {summary.exit_count}
            </div>
          </div>
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
            <div className="text-[11px] text-amber-300">Avg Accuracy</div>
            <div className="text-xl font-bold text-amber-200">{summary.avg_accuracy_pct}%</div>
          </div>
          <div className="rounded-xl border border-slate-700 bg-slate-900 p-3">
            <div className="text-[11px] text-slate-400">Avg Response</div>
            <div className="text-xl font-bold text-white">
              {(summary.avg_response_ms / 1000).toFixed(2)}s
            </div>
          </div>
        </div>
      )}

      {/* Society Vehicle Brand / Make Count Analytics */}
      {summary?.society_brand_counts && Object.keys(summary.society_brand_counts).length > 0 && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-amber-300">
                Society Vehicle Brand Distribution (Unique Vehicles / Logos)
              </h3>
              <p className="text-[11px] text-slate-400">
                Click any brand chip to filter logs &amp; reports (counts unique plates across scans &amp; registered fleet; hover for total gate entries)
              </p>
            </div>
            {filters.vehicle_brand !== 'all' && (
              <button
                type="button"
                onClick={() => setFilters({ ...filters, vehicle_brand: 'all' })}
                className="text-xs text-sky-300 hover:underline"
              >
                Show All Brands
              </button>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {Object.entries(summary.society_brand_counts).map(([brand, uniqueCount]) => {
              const entryCount = summary.brand_breakdown?.[brand] || 0;
              const active = filters.vehicle_brand === brand;
              return (
                <button
                  key={brand}
                  type="button"
                  title={`${brand}: ${uniqueCount} unique vehicle(s) · ${entryCount} gate entry/exit log(s)`}
                  onClick={() =>
                    setFilters({
                      ...filters,
                      vehicle_brand: active ? 'all' : brand,
                    })
                  }
                  className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                    active
                      ? 'border-amber-400 bg-amber-500/20 text-amber-100'
                      : 'border-slate-700 bg-slate-950/80 text-slate-200 hover:border-amber-500/45'
                  }`}
                >
                  <span>{brand}</span>
                  <span className="rounded-md bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-amber-300">
                    {uniqueCount}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Results Table with compact customizable columns, bounded dual scroll & uncropped thumbnails */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-hidden">
        <div className="max-h-[65vh] overflow-auto">
          <table className="w-full table-auto text-left text-[11px] leading-tight">
            <thead className="sticky top-0 z-10 bg-slate-950 text-[10px] uppercase text-slate-400 border-b border-slate-800">
              <tr>
                <th className="px-1.5 py-1.5 w-6">
                  <input
                    type="checkbox"
                    checked={allVisibleSelected}
                    onChange={toggleSelectAll}
                    title="Select all visible rows"
                  />
                </th>
                {cols.timestamp && <th className="px-1.5 py-1.5 whitespace-nowrap w-px">Time</th>}
                {cols.plate_flat && <th className="px-1.5 py-1.5 whitespace-nowrap">Vehicle &amp; Flat</th>}
                {cols.vehicle_type && <th className="px-1.5 py-1.5 whitespace-nowrap w-px">Type</th>}
                {cols.owner_name && <th className="px-1.5 py-1.5 whitespace-nowrap">Member</th>}
                {cols.status_action && <th className="px-1.5 py-1.5 whitespace-nowrap">Status &amp; Action</th>}
                {cols.camera && <th className="px-1.5 py-1.5 whitespace-nowrap">Camera</th>}
                {cols.confidence && <th className="px-1.5 py-1.5 whitespace-nowrap w-px">Acc</th>}
                {cols.images && <th className="px-1.5 py-1.5 whitespace-nowrap w-px">Images (Main·Mark·Plate)</th>}
                <th className="px-1.5 py-1.5 text-right whitespace-nowrap w-px">Del</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {loading ? (
                <tr>
                  <td colSpan={Math.max(3, Object.values(cols).filter(Boolean).length + 2)} className="px-4 py-6 text-center text-slate-400">
                    <RefreshCw className="h-4 w-4 animate-spin inline mr-2" />
                    Querying rolling logs...
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={Math.max(3, Object.values(cols).filter(Boolean).length + 2)} className="px-4 py-6 text-center text-slate-500">
                    No logs match the selected filters.
                  </td>
                </tr>
              ) : (
                items.slice((page - 1) * pageSize, page * pageSize).map((row) => {
                  const tsObj = parseUtcDate(row.timestamp);
                  const tsValid = !Number.isNaN(tsObj.getTime());
                  const hoverReason =
                    row.barrier_error ||
                    row.status_reason ||
                    (row.barrier_action === 'ERROR'
                      ? 'Barrier relay communication failed — check Settings or USB/HTTP relay connection'
                      : '');
                  return (
                    <tr key={row.id} className="hover:bg-slate-800/35">
                      <td className="px-1.5 py-1">
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(row.id)}
                          onChange={() => toggleSelectRow(row.id)}
                        />
                      </td>
                      {cols.timestamp && (
                        <td className="px-1.5 py-1 text-slate-300 whitespace-nowrap">
                          <div className="font-semibold text-[11px] text-white">
                            {tsValid ? formatDatePart(tsObj) : '—'}
                          </div>
                          <div className="font-mono text-[10px] text-emerald-300">
                            {tsValid ? formatTimePart(tsObj) : '—'}
                          </div>
                          <span className="inline-flex items-center gap-0.5 text-[10px] text-sky-400">
                            <Clock className="h-2.5 w-2.5" />
                            {(row.response_time_ms / 1000).toFixed(2)}s
                          </span>
                        </td>
                      )}
                      {cols.plate_flat && (
                        <td className="px-1.5 py-1 whitespace-nowrap">
                          <div className="flex flex-col items-start gap-0.5">
                            {row.detected_text ? (
                              <button
                                type="button"
                                onClick={() => setSelectedPlate(row.detected_text)}
                                className={`font-mono text-[11px] font-bold px-1.5 py-0 rounded ${getAccuracyBorderClass(
                                  row.confidence
                                )}`}
                              >
                                {row.detected_text}
                              </button>
                            ) : (
                              <span className="font-mono text-[10px] text-rose-300 border border-rose-500/60 px-1.5 py-0 rounded">
                                UNREADABLE
                              </span>
                            )}
                            <span className="text-[10px] font-medium text-slate-300">
                              {row.flat_number ? `Flat ${row.flat_number}` : 'Non-Member'}
                            </span>
                          </div>
                        </td>
                      )}
                      {cols.vehicle_type && (
                        <td className="px-1.5 py-1 whitespace-nowrap">
                          <div className="flex flex-col items-start gap-0.5">
                            <span className="inline-flex items-center rounded border border-slate-700 bg-slate-800/80 px-1.5 py-0 text-[10px] font-semibold text-sky-200">
                              {row.vehicle_type || 'Unknown'}
                            </span>
                            {row.vehicle_brand && row.vehicle_brand !== 'Unknown' && (
                              <span className="inline-flex items-center rounded border border-amber-500/35 bg-amber-500/15 px-1.5 py-0 text-[9px] font-bold text-amber-200">
                                {row.vehicle_brand}
                                {row.vehicle_model ? ` · ${row.vehicle_model}` : ''}
                              </span>
                            )}
                          </div>
                        </td>
                      )}
                      {cols.owner_name && (
                        <td className="px-1.5 py-1 text-slate-300 whitespace-nowrap">
                          <div className="font-medium text-[11px] text-white">{row.member_name || 'Non-Member'}</div>
                        </td>
                      )}
                      {cols.status_action && (
                        <td className="px-1.5 py-1 space-y-0.5 whitespace-nowrap">
                          <div className="flex flex-wrap items-center gap-1">
                            {row.log_tag && (
                              <StatusBadge value={row.log_tag.replaceAll(' ', '_')} title={hoverReason} />
                            )}
                            <StatusBadge value={row.barrier_action} title={hoverReason} />
                          </div>
                          <div>
                            <StatusBadge value={row.scan_status} title={hoverReason} />
                          </div>
                        </td>
                      )}
                      {cols.camera && (
                        <td className="px-1.5 py-1 text-slate-300 whitespace-nowrap">
                          <div className="truncate max-w-[125px] text-[11px]" title={row.camera_name}>{row.camera_name}</div>
                          <span className="text-[9px] font-bold text-sky-300">{row.camera_type}</span>
                        </td>
                      )}
                      {cols.confidence && (
                        <td className="px-1.5 py-1 font-semibold text-[11px] text-white whitespace-nowrap">
                          {Math.round((row.confidence || 0) * 100)}%
                        </td>
                      )}
                      {cols.images && (
                        <td className="px-1.5 py-1 whitespace-nowrap">
                          <div className="flex items-center gap-1 shrink-0">
                            {(row.snapshot_urls || []).slice(0, 3).map((u, idx) => (
                              <button
                                key={idx}
                                type="button"
                                onClick={() => setLightboxState({ scan: row, index: idx })}
                                title={['Main', 'Marked', 'Plate'][idx] || `Image ${idx + 1}`}
                                className="group relative shrink-0 rounded border border-slate-700 hover:border-emerald-400 bg-slate-950 overflow-hidden"
                              >
                                <img
                                  src={buildMediaUrl(u)}
                                  alt={['Main', 'Marked', 'Plate'][idx] || `Img ${idx + 1}`}
                                  className="h-9 w-14 min-w-[56px] object-contain bg-slate-950"
                                />
                                <span className="absolute bottom-0 inset-x-0 bg-slate-950/85 text-[8px] font-semibold text-slate-200 text-center leading-tight">
                                  {['Main', 'Marked', 'Plate'][idx]}
                                </span>
                              </button>
                            ))}
                          </div>
                        </td>
                      )}
                      <td className="px-1.5 py-1 text-right">
                        <button
                          type="button"
                          disabled={deleting}
                          onClick={() => handleDeleteSingle(row)}
                          title="Delete log and saved images"
                          className="rounded border border-slate-700 hover:border-rose-500/60 hover:bg-rose-500/15 p-1 text-slate-400 hover:text-rose-300"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <PaginationBar
          page={page}
          pageSize={pageSize}
          total={items.length}
          onPageChange={setPage}
          onPageSizeChange={(sz) => {
            setPageSize(sz);
            setPage(1);
          }}
          itemLabel="logs"
        />
      </div>

      <ScanImageLightbox
        scan={lightboxState.scan}
        initialIndex={lightboxState.index}
        onClose={() => setLightboxState({ scan: null, index: 0 })}
      />
      <PlateHistoryModal plateText={selectedPlate} onClose={() => setSelectedPlate(null)} />
    </div>
  );
}
