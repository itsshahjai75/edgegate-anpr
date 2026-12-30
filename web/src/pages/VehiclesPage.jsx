import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Car,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  Edit2,
  FileSpreadsheet,
  FileText,
  Plus,
  Search,
  ToggleLeft,
  ToggleRight,
  Trash2,
  Upload,
  Users,
  X,
} from 'lucide-react';
import api, { downloadAuthenticatedFile } from '../api/client';
import PaginationBar from '../components/PaginationBar';
import PlateHistoryModal from '../components/PlateHistoryModal';
import ProgressModal from '../components/ProgressModal';
import { appToast } from '../components/ToastProvider';

function formatApiError(err, fallback = 'Something went wrong. Please check your entries and try again.') {
  const detail = err?.response?.data?.detail;
  if (!detail) return err?.message || fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === 'string') return item;
        const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : '';
        const msg = item.msg || 'Invalid value';
        return field ? `${field}: ${msg}` : msg;
      })
      .join(' · ');
  }
  if (typeof detail === 'object' && detail.message) return detail.message;
  return fallback;
}

const EMPTY_FORM = {
  plate_number: '',
  resident_id: '',
  owner_name: '',
  flat_number: '',
  mobile_number: '',
  email: '',
  company_name: '',
  vehicle_type: 'Car',
  notes: '',
  is_active: true,
};

const EMPTY_RESIDENT = {
  name: '',
  plate_number: '',
  vehicle_type: '4-Wheeler',
  flat_number: '',
  mobile_number: '',
  email: '',
  app_username: '',
  app_password: '',
};

export default function VehiclesPage() {
  const [subTab, setSubTab] = useState('vehicles'); // vehicles | residents | bulk | csv
  const [vehicles, setVehicles] = useState([]);
  const [residents, setResidents] = useState([]);
  const [search, setSearch] = useState('');
  const [activeOnly, setActiveOnly] = useState(false);

  // Pagination states
  const [vehPage, setVehPage] = useState(1);
  const [vehPageSize, setVehPageSize] = useState(25);
  const [resPage, setResPage] = useState(1);
  const [resPageSize, setResPageSize] = useState(12);
  const [bulkPage, setBulkPage] = useState(1);
  const [bulkPageSize, setBulkPageSize] = useState(25);

  // Vehicle modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState('');
  const [modalError, setModalError] = useState('');
  const [saving, setSaving] = useState(false);

  // Resident modal
  const [resModalOpen, setResModalOpen] = useState(false);
  const [editingResId, setEditingResId] = useState(null);
  const [resForm, setResForm] = useState(EMPTY_RESIDENT);

  // Bulk Excel upload & CSV/Text paste state
  const [bulkBatch, setBulkBatch] = useState(null);
  const [uploadingBulk, setUploadingBulk] = useState(false);
  const [uploadProgress, setUploadProgress] = useState({
    open: false,
    title: 'Importing Vehicles & Residents',
    subtitle: '',
    percent: 0,
    statusText: '',
    status: 'running',
    errorDetail: '',
  });
  const [editingItemId, setEditingItemId] = useState(null);
  const [itemEditDraft, setItemEditDraft] = useState({});
  const [bulkMsg, setBulkMsg] = useState('');
  const [failedExpanded, setFailedExpanded] = useState(true);
  const [csvText, setCsvText] = useState('');
  const [csvOrder, setCsvOrder] = useState('auto'); // auto | plate_flat | flat_plate

  // Duplicate acknowledgment modal (#4: OK hidden until user picks Replace or Skip)
  const [dupChoice, setDupChoice] = useState(''); // '' | 'replace' | 'skip'
  const [resolvingDup, setResolvingDup] = useState(false);

  const [plateHistory, setPlateHistory] = useState(null);

  const loadVehicles = async () => {
    const res = await api.get('/api/vehicles', {
      params: { search: search || undefined, active_only: activeOnly },
    });
    setVehicles(res.data);
  };

  const loadResidents = async () => {
    const res = await api.get('/api/residents', {
      params: { search: search || undefined },
    });
    setResidents(res.data);
  };

  const loadLatestBatch = async () => {
    const res = await api.get('/api/vehicles/bulk/batches/latest').catch(() => ({ data: null }));
    if (res.data) setBulkBatch(res.data);
  };

  useEffect(() => {
    setVehPage(1);
    setResPage(1);
    loadVehicles();
    loadResidents();
    loadLatestBatch();
    const onSync = (e) => {
      const d = e.detail || {};
      if (d.domain === 'vehicles' || d.domain === 'residents' || d.domain === 'scans') {
        loadVehicles();
        loadResidents();
      }
    };
    window.addEventListener('edgegate:sync', onSync);
    return () => window.removeEventListener('edgegate:sync', onSync);
  }, [search, activeOnly]);

  const openCreateVehicle = () => {
    setEditingId(null);
    setForm({
      ...EMPTY_FORM,
      vehicle_type: '4-Wheeler',
      resident_id: '',
    });
    setModalError('');
    setModalOpen(true);
  };

  const openEditVehicle = (v) => {
    setEditingId(v.id);
    setForm({
      plate_number: v.plate_number,
      resident_id: v.resident_id ? String(v.resident_id) : '',
      owner_name: v.owner_name || '',
      flat_number: v.flat_number || '',
      mobile_number: v.mobile_number || '',
      email: v.email || '',
      company_name: v.company_name || '',
      vehicle_type: v.vehicle_type || '4-Wheeler',
      notes: v.notes || '',
      is_active: v.is_active,
    });
    setModalError('');
    setModalOpen(true);
  };

  const handleSaveVehicle = async (e) => {
    e.preventDefault();
    setModalError('');
    if (!form.plate_number.trim()) {
      setModalError('Number Plate is required.');
      return;
    }
    if (!form.flat_number.trim() && !form.resident_id) {
      setModalError('Flat Number is required when not linking an existing resident with a flat.');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        ...form,
        resident_id: form.resident_id ? Number(form.resident_id) : null,
      };
      if (editingId) {
        await api.put(`/api/vehicles/${editingId}`, payload);
      } else {
        await api.post('/api/vehicles', payload);
      }
      setModalOpen(false);
      await Promise.all([loadVehicles(), loadResidents()]);
    } catch (err) {
      setModalError(formatApiError(err, 'Failed to save vehicle.'));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveResident = async (e) => {
    e.preventDefault();
    setModalError('');
    if (!resForm.name.trim()) {
      setModalError('Resident Full Name is required.');
      return;
    }
    if (!editingResId && !resForm.plate_number.trim()) {
      setModalError('Vehicle / Number Plate is required for creating a user.');
      return;
    }
    setSaving(true);
    try {
      const payload = { ...resForm };
      if (!payload.app_password) delete payload.app_password;
      if (editingResId) {
        delete payload.plate_number;
        delete payload.vehicle_type;
        await api.put(`/api/residents/${editingResId}`, payload);
      } else {
        await api.post('/api/residents', payload);
      }
      setResModalOpen(false);
      await Promise.all([loadResidents(), loadVehicles()]);
    } catch (err) {
      setModalError(formatApiError(err, 'Failed to save resident profile.'));
    } finally {
      setSaving(false);
    }
  };

  const pollBulkJob = async (jobId, fileLabel) => {
    for (let tick = 0; tick < 600; tick += 1) {
      await new Promise((r) => setTimeout(r, 300));
      const res = await api.get(`/api/vehicles/bulk/jobs/${jobId}`, { silentToast: true, timeout: 15000 });
      const job = res.data || {};
      const pct = Number(job.percent ?? 20);
      setUploadProgress((prev) => ({
        ...prev,
        percent: pct,
        statusText: job.phase || `Processing ${job.processed || 0}/${job.total || '?'} rows...`,
      }));
      if (job.status === 'COMPLETED' && job.result) {
        return job.result;
      }
      if (job.status === 'FAILED') {
        throw new Error(job.error || job.phase || `Bulk import failed for ${fileLabel}`);
      }
    }
    throw new Error('Upload took too long to report completion. Refresh Vehicles to check batch status.');
  };

  const handleBulkUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingBulk(true);
    setBulkMsg('');
    setError('');
    setDupChoice('');
    setUploadProgress({
      open: true,
      title: 'Importing Excel / CSV Sheet',
      subtitle: file.name,
      percent: 5,
      statusText: 'Uploading file to EdgeGate server...',
      status: 'running',
      errorDetail: '',
    });
    try {
      const fd = new FormData();
      fd.append('file', file);
      const startRes = await api.post('/api/vehicles/bulk/upload-start', fd, {
        timeout: 120000,
        silentToast: true,
        onUploadProgress: (evt) => {
          if (evt.total) {
            const upPct = Math.min(18, Math.max(5, Math.round((evt.loaded / evt.total) * 18)));
            setUploadProgress((prev) => ({
              ...prev,
              percent: upPct,
              statusText: `Uploading ${file.name} (${upPct}%)...`,
            }));
          }
        },
      });
      const jobId = startRes.data?.job_id;
      const result = jobId ? await pollBulkJob(jobId, file.name) : startRes.data;
      setUploadProgress((prev) => ({
        ...prev,
        percent: 100,
        status: 'success',
        statusText: `Done: ${result.imported_count} imported of ${result.total_rows} rows.`,
      }));
      setBulkBatch(result);
      setBulkPage(1);
      setFailedExpanded(true);
      const okMsg =
        result.message ||
        `Added ${result.imported_count} of ${result.total_rows} entries (${result.unresolved_count} flagged for review).`;
      setBulkMsg(okMsg);
      appToast.success('Bulk import complete', okMsg);
      await Promise.all([loadVehicles(), loadResidents()]);
      setTimeout(() => setUploadProgress((prev) => ({ ...prev, open: false })), 600);
    } catch (err) {
      const errMsg = formatApiError(
        err,
        'Bulk Excel/CSV upload failed. Please check the file format and try again.'
      );
      setError(errMsg);
      setUploadProgress((prev) => ({
        ...prev,
        percent: 100,
        status: 'error',
        statusText: 'Import stopped with errors',
        errorDetail: errMsg,
      }));
      appToast.error('Bulk upload failed', errMsg, 9000);
    } finally {
      setUploadingBulk(false);
      e.target.value = '';
    }
  };

  const handleTextUpload = async () => {
    if (!csvText.trim()) {
      setError('Please paste or type at least one line (e.g. gj013ab1234 a-101).');
      return;
    }
    setUploadingBulk(true);
    setBulkMsg('');
    setError('');
    setDupChoice('');
    setUploadProgress({
      open: true,
      title: 'Importing Pasted Entries',
      subtitle: 'Quick CSV / Text Batch',
      percent: 10,
      statusText: 'Sending lines to EdgeGate server...',
      status: 'running',
      errorDetail: '',
    });
    try {
      const startRes = await api.post(
        '/api/vehicles/bulk/text-upload-start',
        {
          text: csvText,
          column_order: csvOrder,
          duplicate_action: 'ask',
        },
        { silentToast: true, timeout: 60000 }
      );
      const jobId = startRes.data?.job_id;
      const result = jobId ? await pollBulkJob(jobId, 'pasted CSV') : startRes.data;
      setUploadProgress((prev) => ({
        ...prev,
        percent: 100,
        status: 'success',
        statusText: `Done: ${result.imported_count} imported of ${result.total_rows} entries.`,
      }));
      setBulkBatch(result);
      setBulkPage(1);
      setFailedExpanded(true);
      const okMsg =
        result.message ||
        `Added ${result.imported_count} of ${result.total_rows} entries (${result.unresolved_count} need correction).`;
      setBulkMsg(okMsg);
      appToast.success('CSV import complete', okMsg);
      await Promise.all([loadVehicles(), loadResidents()]);
      setTimeout(() => setUploadProgress((prev) => ({ ...prev, open: false })), 600);
    } catch (err) {
      const errMsg = formatApiError(
        err,
        'Quick CSV/text upload failed. Check your lines and try again.'
      );
      setError(errMsg);
      setUploadProgress((prev) => ({
        ...prev,
        percent: 100,
        status: 'error',
        statusText: 'CSV import failed',
        errorDetail: errMsg,
      }));
      appToast.error('CSV upload failed', errMsg, 9000);
    } finally {
      setUploadingBulk(false);
    }
  };

  const handleResolveDuplicates = async () => {
    if (!bulkBatch?.id || !dupChoice) return;
    setResolvingDup(true);
    setError('');
    try {
      const res = await api.post(`/api/vehicles/bulk/batches/${bulkBatch.id}/resolve-duplicates`, {
        action: dupChoice,
      });
      setBulkBatch(res.data);
      setDupChoice('');
      setBulkMsg(
        res.data.message ||
          `Duplicates ${dupChoice === 'replace' ? 'replaced' : 'skipped'}. Total imported: ${res.data.imported_count}/${res.data.total_rows}.`
      );
      await Promise.all([loadVehicles(), loadResidents()]);
    } catch (err) {
      setError(formatApiError(err, 'Failed to resolve duplicate plates.'));
    } finally {
      setResolvingDup(false);
    }
  };

  const handleDownloadTemplate = async () => {
    setError('');
    try {
      await downloadAuthenticatedFile(
        '/api/vehicles/bulk/template',
        'EdgeGate_Bulk_Vehicle_Template.xlsx'
      );
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to download Excel template.');
    }
  };

  const handleExportInvalid = async () => {
    if (!bulkBatch?.id) return;
    setError('');
    try {
      await downloadAuthenticatedFile(
        `/api/vehicles/bulk/batches/${bulkBatch.id}/export-invalid`,
        `EdgeGate_Invalid_Rows_Batch_${bulkBatch.id}.xlsx`
      );
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to export invalid rows.');
    }
  };

  const handleSaveInlineItem = async (itemId) => {
    setError('');
    try {
      await api.put(`/api/vehicles/bulk/items/${itemId}`, itemEditDraft);
      setEditingItemId(null);
      if (bulkBatch?.id) {
        const res = await api.get(`/api/vehicles/bulk/batches/${bulkBatch.id}`);
        setBulkBatch(res.data);
      }
      await Promise.all([loadVehicles(), loadResidents()]);
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to update row.');
    }
  };

  const handleDeleteAllInvalid = async () => {
    if (!bulkBatch?.id) return;
    await api.delete(`/api/vehicles/bulk/batches/${bulkBatch.id}/invalid`);
    const res = await api.get(`/api/vehicles/bulk/batches/${bulkBatch.id}`);
    setBulkBatch(res.data);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white">Residents, Vehicles &amp; Bulk Excel Import</h2>
          <p className="text-xs text-slate-400">
            Every vehicle links to a Resident Profile (Flat, Mobile, Email) for Resident App alerts &amp; 90-day tracking
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => {
              setEditingResId(null);
              setResForm(EMPTY_RESIDENT);
              setModalError('');
              setResModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 px-3.5 py-2 text-xs font-semibold text-sky-200"
          >
            <Users className="h-4 w-4" />
            Add Resident Profile
          </button>
          <button
            type="button"
            onClick={openCreateVehicle}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3.5 py-2 text-xs font-semibold text-slate-950"
          >
            <Plus className="h-4 w-4" />
            Add / Map Vehicle
          </button>
        </div>
      </div>

      {/* Sub-navigation */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-3">
        {[
          { id: 'vehicles', label: `Vehicles (${vehicles.length})`, icon: Car },
          { id: 'residents', label: `Resident Profiles (${residents.length})`, icon: Users },
          { id: 'bulk', label: 'Bulk Excel / CSV Upload', icon: FileSpreadsheet },
          { id: 'csv', label: 'Quick CSV / Text Paste', icon: FileText },
        ].map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setSubTab(t.id)}
              className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                subTab === t.id
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                  : 'bg-slate-900 text-slate-400 border border-slate-800 hover:text-white'
              }`}
            >
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200 flex items-center justify-between gap-2">
          <span>{error}</span>
          <button type="button" onClick={() => setError('')} className="text-rose-300 hover:text-white">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {(subTab === 'vehicles' || subTab === 'residents') && (
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search plate, member name, flat number, or mobile..."
              className="w-full rounded-lg border border-slate-700 bg-slate-900 pl-9 pr-3 py-2 text-sm text-white"
            />
          </div>
          {subTab === 'vehicles' && (
            <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={activeOnly}
                onChange={(e) => setActiveOnly(e.target.checked)}
                className="rounded border-slate-700 bg-slate-900 text-emerald-500"
              />
              Active only
            </label>
          )}
        </div>
      )}

      {/* TAB 1: VEHICLES */}
      {subTab === 'vehicles' && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-hidden">
          <div className="max-h-[60vh] overflow-auto">
            <table className="w-full min-w-[900px] text-left text-xs">
              <thead className="sticky top-0 z-10 bg-slate-950 text-[11px] uppercase text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="px-4 py-3 whitespace-nowrap">Plate Number</th>
                  <th className="px-4 py-3 whitespace-nowrap">Member / Owner</th>
                  <th className="px-4 py-3 whitespace-nowrap">Flat &amp; Contact</th>
                  <th className="px-4 py-3 whitespace-nowrap">Type</th>
                  <th className="px-4 py-3 whitespace-nowrap">Status</th>
                  <th className="px-4 py-3 text-right whitespace-nowrap">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {vehicles.slice((vehPage - 1) * vehPageSize, vehPage * vehPageSize).map((v) => (
                  <tr key={v.id} className="hover:bg-slate-800/40">
                    <td className="px-4 py-3 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setPlateHistory(v.plate_number)}
                        className="font-mono font-bold text-emerald-300 hover:underline"
                      >
                        {v.plate_number}
                      </button>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <div className="font-medium text-white">{v.owner_name || (v.flat_number ? `Flat ${v.flat_number}` : 'Resident')}</div>
                      {v.company_name && <div className="text-[11px] text-slate-400">{v.company_name}</div>}
                    </td>
                    <td className="px-4 py-3 text-slate-300 whitespace-nowrap">
                      <div>{v.flat_number ? `Flat ${v.flat_number}` : '-'}</div>
                      <div className="text-[11px] text-slate-400">
                        {v.mobile_number || ''} {v.email ? `· ${v.email}` : ''}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-slate-300 whitespace-nowrap">{v.vehicle_type || '4-Wheeler'}</td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={async () => {
                          await api.patch(`/api/vehicles/${v.id}/toggle`);
                          await loadVehicles();
                        }}
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          v.is_active
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-slate-700/60 text-slate-400'
                        }`}
                      >
                        {v.is_active ? <ToggleRight className="h-3.5 w-3.5" /> : <ToggleLeft className="h-3.5 w-3.5" />}
                        {v.is_active ? 'Active' : 'Disabled'}
                      </button>
                    </td>
                    <td className="px-4 py-3 text-right space-x-1 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => openEditVehicle(v)}
                        className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
                      >
                        <Edit2 className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.delete(`/api/vehicles/${v.id}`);
                          await loadVehicles();
                        }}
                        className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-slate-800"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
                {vehicles.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                      No vehicles found. Add manually, paste CSV text, or upload a Bulk Excel sheet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <PaginationBar
            page={vehPage}
            pageSize={vehPageSize}
            total={vehicles.length}
            onPageChange={setVehPage}
            onPageSizeChange={(sz) => {
              setVehPageSize(sz);
              setVehPage(1);
            }}
            itemLabel="vehicles"
          />
        </div>
      )}

      {/* TAB 2: RESIDENT PROFILES */}
      {subTab === 'residents' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {residents.slice((resPage - 1) * resPageSize, resPage * resPageSize).map((r) => (
              <div key={r.id} className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold text-white">{r.name}</div>
                    <div className="text-xs text-emerald-300 font-semibold">
                      {r.flat_number ? `Flat ${r.flat_number}` : 'Flat Optional'}
                    </div>
                  </div>
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingResId(r.id);
                        setResForm({
                          name: r.name,
                          plate_number: '',
                          vehicle_type: '4-Wheeler',
                          flat_number: r.flat_number || '',
                          mobile_number: r.mobile_number || '',
                          email: r.email || '',
                          app_username: r.app_username || r.mobile_number || '',
                          app_password: '',
                        });
                        setModalError('');
                        setResModalOpen(true);
                      }}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
                    >
                      <Edit2 className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        await api.delete(`/api/residents/${r.id}`);
                        await Promise.all([loadResidents(), loadVehicles()]);
                      }}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-slate-800"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                <div className="text-xs text-slate-400 space-y-0.5">
                  <div>Mobile: {r.mobile_number || 'Optional / Not set'}</div>
                  {r.email && <div>Email: {r.email}</div>}
                  <div>
                    Resident App Login:{' '}
                    <span className="font-mono text-slate-200">{r.app_username || r.mobile_number || 'Auto'}</span>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {(r.vehicles || []).map((v) => (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => setPlateHistory(v.plate_number)}
                      className="rounded border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-200"
                    >
                      {v.plate_number}
                    </button>
                  ))}
                  {(r.vehicles || []).length === 0 && (
                    <span className="text-[11px] text-slate-500">No vehicles linked yet</span>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="rounded-xl border border-slate-800 overflow-hidden">
            <PaginationBar
              page={resPage}
              pageSize={resPageSize}
              total={residents.length}
              onPageChange={setResPage}
              onPageSizeChange={(sz) => {
                setResPageSize(sz);
                setResPage(1);
              }}
              pageSizeOptions={[12, 24, 48, 96]}
              itemLabel="residents"
            />
          </div>
        </div>
      )}

      {/* TAB 3: BULK EXCEL / CSV TEMPLATE & VALIDATION */}
      {subTab === 'bulk' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-sm font-bold text-white">Bulk Excel / CSV Vehicle Upload</h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Only <strong>Plate Number</strong> and <strong>Flat Number</strong> are mandatory (Member Name, Mobile &amp; Email are optional). Valid entries import immediately (e.g. 5/100) while problematic rows appear in the expandable error box below.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={handleDownloadTemplate}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 px-3.5 py-2 text-xs font-semibold text-sky-200"
              >
                <Download className="h-4 w-4" />
                Download Excel Template (.xlsx)
              </button>
              <label className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-3.5 py-2 text-xs font-semibold text-slate-950 cursor-pointer">
                <Upload className="h-4 w-4" />
                {uploadingBulk ? 'Uploading & Validating...' : 'Upload Excel (.xlsx) or CSV (.csv)'}
                <input type="file" accept=".xlsx,.xlsm,.csv" onChange={handleBulkUpload} className="hidden" />
              </label>
            </div>
          </div>

          {bulkMsg && (
            <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200 flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">{bulkMsg}</span>
              {bulkBatch?.pending_duplicate_count > 0 && (
                <span className="text-amber-300 font-bold">
                  {bulkBatch.pending_duplicate_count} duplicate plate(s) awaiting your action!
                </span>
              )}
            </div>
          )}

          {bulkBatch && (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
                  <div className="text-[11px] text-slate-400">Added / Total</div>
                  <div className="text-xl font-bold text-white">
                    {bulkBatch.imported_count} / {bulkBatch.total_rows}
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3">
                  <div className="text-[11px] text-emerald-300">Imported</div>
                  <div className="text-xl font-bold text-emerald-200">{bulkBatch.imported_count}</div>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
                  <div className="text-[11px] text-amber-300">Duplicates</div>
                  <div className="text-xl font-bold text-amber-200">{bulkBatch.duplicate_count}</div>
                </div>
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
                  <div className="text-[11px] text-rose-300">Invalid Plate</div>
                  <div className="text-xl font-bold text-rose-200">{bulkBatch.invalid_syntax_count}</div>
                </div>
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
                  <div className="text-[11px] text-rose-300">Missing Plate / Flat</div>
                  <div className="text-xl font-bold text-rose-200">{bulkBatch.missing_fields_count}</div>
                </div>
              </div>

              {/* Expandable Failed Rows Summary Box */}
              {(bulkBatch.failed_items?.length > 0 || bulkBatch.unresolved_count > 0) && (
                <div className="rounded-2xl border border-rose-500/40 bg-rose-950/20 overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setFailedExpanded((v) => !v)}
                    className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-rose-500/10 transition"
                  >
                    <div className="flex items-center gap-2 text-xs font-bold text-rose-200">
                      {failedExpanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                      <AlertTriangle className="h-4 w-4 text-rose-400" />
                      <span>
                        {bulkBatch.unresolved_count} entries were not added (Click to {failedExpanded ? 'collapse' : 'expand'} exact error details)
                      </span>
                    </div>
                    <span className="text-[11px] text-rose-300">Fix inline or export Excel</span>
                  </button>

                  {failedExpanded && (
                    <div className="border-t border-rose-500/30 max-h-64 overflow-auto divide-y divide-rose-500/20 px-4 py-2 text-xs">
                      {(bulkBatch.items || [])
                        .filter((it) => !it.resolved)
                        .map((it) => (
                          <div key={it.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                            <div className="space-y-0.5">
                              <div className="font-semibold text-white">
                                Row #{it.row_number}: Plate{' '}
                                <span className="font-mono text-amber-300">{it.raw_plate || '(empty)'}</span> · Flat{' '}
                                <span className="text-sky-300">{it.flat_number || '(empty)'}</span>
                                {it.member_name ? ` · Name: ${it.member_name}` : ''}
                                {it.email ? ` · Email: ${it.email}` : ''}
                              </div>
                              <div className="text-[11px] text-rose-300">{it.error_reason}</div>
                            </div>
                            <span className="rounded bg-rose-500/20 border border-rose-500/40 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                              {it.validation_status}
                            </span>
                          </div>
                        ))}
                    </div>
                  )}
                </div>
              )}

              <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-hidden">
                <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-xs font-bold text-white">
                      Flagged / Unadded Rows ({bulkBatch.unresolved_count} pending)
                    </h4>
                    <p className="text-[11px] text-slate-400">
                      Edit inline to add directly, Delete All invalid, or Export to Excel for correction.
                    </p>
                  </div>
                  {bulkBatch.unresolved_count > 0 && (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={handleExportInvalid}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 hover:bg-amber-500/25 px-3 py-1.5 text-xs font-semibold text-amber-200"
                      >
                        <Download className="h-3.5 w-3.5" />
                        Export Invalid (.xlsx)
                      </button>
                      <button
                        type="button"
                        onClick={handleDeleteAllInvalid}
                        className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-200"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        Delete All Invalid
                      </button>
                    </div>
                  )}
                </div>

                <div className="max-h-[55vh] overflow-auto">
                  <table className="w-full min-w-[920px] text-left text-xs">
                    <thead className="sticky top-0 z-10 bg-slate-950 text-[11px] uppercase text-slate-400 border-b border-slate-800">
                      <tr>
                        <th className="px-3 py-2.5 whitespace-nowrap">Row</th>
                        <th className="px-3 py-2.5 whitespace-nowrap">Plate *</th>
                        <th className="px-3 py-2.5 whitespace-nowrap">Member Name</th>
                        <th className="px-3 py-2.5 whitespace-nowrap">Flat *</th>
                        <th className="px-3 py-2.5 whitespace-nowrap">Mobile</th>
                        <th className="px-3 py-2.5 whitespace-nowrap">Status / Issue</th>
                        <th className="px-3 py-2.5 text-right whitespace-nowrap">Edit</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800">
                      {(bulkBatch.items || [])
                        .filter((it) => !it.resolved)
                        .slice((bulkPage - 1) * bulkPageSize, bulkPage * bulkPageSize)
                        .map((it) => {
                          const editing = editingItemId === it.id;
                          return (
                            <tr key={it.id} className="bg-rose-500/5">
                              <td className="px-3 py-2.5 text-slate-400">#{it.row_number}</td>
                              <td className="px-3 py-2.5">
                                {editing ? (
                                  <input
                                    type="text"
                                    value={itemEditDraft.raw_plate ?? ''}
                                    onChange={(e) =>
                                      setItemEditDraft({ ...itemEditDraft, raw_plate: e.target.value })
                                    }
                                    className="w-28 rounded border border-slate-600 bg-slate-950 px-2 py-1 font-mono text-xs text-white"
                                  />
                                ) : (
                                  <span className="font-mono text-white">{it.raw_plate || '-'}</span>
                                )}
                              </td>
                              <td className="px-3 py-2.5">
                                {editing ? (
                                  <input
                                    type="text"
                                    value={itemEditDraft.member_name ?? ''}
                                    onChange={(e) =>
                                      setItemEditDraft({ ...itemEditDraft, member_name: e.target.value })
                                    }
                                    className="w-32 rounded border border-slate-600 bg-slate-950 px-2 py-1 text-xs text-white"
                                  />
                                ) : (
                                  it.member_name || '-'
                                )}
                              </td>
                              <td className="px-3 py-2.5">
                                {editing ? (
                                  <input
                                    type="text"
                                    value={itemEditDraft.flat_number ?? ''}
                                    onChange={(e) =>
                                      setItemEditDraft({ ...itemEditDraft, flat_number: e.target.value })
                                    }
                                    className="w-20 rounded border border-slate-600 bg-slate-950 px-2 py-1 text-xs text-white"
                                  />
                                ) : (
                                  it.flat_number || '-'
                                )}
                              </td>
                              <td className="px-3 py-2.5">
                                {editing ? (
                                  <input
                                    type="text"
                                    value={itemEditDraft.mobile_number ?? ''}
                                    onChange={(e) =>
                                      setItemEditDraft({ ...itemEditDraft, mobile_number: e.target.value })
                                    }
                                    className="w-28 rounded border border-slate-600 bg-slate-950 px-2 py-1 text-xs text-white"
                                  />
                                ) : (
                                  it.mobile_number || '-'
                                )}
                              </td>
                              <td className="px-3 py-2.5">
                                <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                                  <AlertTriangle className="h-3 w-3" />
                                  {it.validation_status} (Non-Member)
                                </span>
                                <div className="text-[11px] text-rose-300 mt-0.5">{it.error_reason}</div>
                              </td>
                              <td className="px-3 py-2.5 text-right whitespace-nowrap">
                                {editing ? (
                                  <div className="inline-flex gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => handleSaveInlineItem(it.id)}
                                      className="rounded bg-emerald-500 px-2.5 py-1 text-[11px] font-bold text-slate-950"
                                    >
                                      Save &amp; Validate
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setEditingItemId(null)}
                                      className="rounded bg-slate-700 px-2 py-1 text-[11px] text-white"
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingItemId(it.id);
                                      setItemEditDraft({
                                        raw_plate: it.raw_plate || '',
                                        member_name: it.member_name || '',
                                        flat_number: it.flat_number || '',
                                        mobile_number: it.mobile_number || '',
                                        email: it.email || '',
                                      });
                                    }}
                                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                                  >
                                    <Edit2 className="h-3 w-3" />
                                    Fix Row
                                  </button>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      {bulkBatch.unresolved_count === 0 && (
                        <tr>
                          <td colSpan={7} className="px-4 py-6 text-center text-emerald-300">
                            <CheckCircle2 className="h-4 w-4 inline mr-1.5" />
                            All rows in this batch are clean and verified!
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>

                <PaginationBar
                  page={bulkPage}
                  pageSize={bulkPageSize}
                  total={(bulkBatch.items || []).filter((it) => !it.resolved).length}
                  onPageChange={setBulkPage}
                  onPageSizeChange={(sz) => {
                    setBulkPageSize(sz);
                    setBulkPage(1);
                  }}
                  itemLabel="flagged rows"
                />
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 4: QUICK CSV / TEXT PASTE UPLOAD (#15, #16) */}
      {subTab === 'csv' && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-white">Quick CSV / Paste Entry Upload</h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Copy &amp; paste columns directly from Excel/Sheets or type lines like <code className="text-emerald-300">gj013ab1234 a-101,</code> (one vehicle per line). Any format of state/central plate is accepted!
                </p>
              </div>
              <div className="flex items-center gap-2">
                <label className="text-xs text-slate-400">Column Order:</label>
                <select
                  value={csvOrder}
                  onChange={(e) => setCsvOrder(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="auto">Auto-Detect (Plate &amp; Flat)</option>
                  <option value="plate_flat">Plate First, Flat Second</option>
                  <option value="flat_plate">Flat First, Plate Second</option>
                </select>
              </div>
            </div>

            <textarea
              rows={9}
              value={csvText}
              onChange={(e) => setCsvText(e.target.value)}
              placeholder={`gj013ab1234 a-101,\ngj02cd2345 b-101,\n22BH1234AA c-204`}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
            />

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <label className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-2 text-xs font-medium text-slate-200 cursor-pointer">
                  <Upload className="h-3.5 w-3.5" />
                  Load .csv into Box
                  <input
                    type="file"
                    accept=".csv,.txt"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      const txt = await f.text();
                      setCsvText(txt);
                      e.target.value = '';
                    }}
                    className="hidden"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => setCsvText('')}
                  className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-400 hover:text-white"
                >
                  Clear Text
                </button>
              </div>

              <button
                type="button"
                disabled={uploadingBulk}
                onClick={handleTextUpload}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 px-4 py-2 text-xs font-bold text-slate-950"
              >
                <Upload className="h-4 w-4" />
                {uploadingBulk ? 'Processing Lines...' : 'Upload & Add Entries'}
              </button>
            </div>
          </div>

          {bulkMsg && (
            <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200">
              {bulkMsg}
            </div>
          )}

          {bulkBatch && (bulkBatch.unresolved_count > 0 || bulkBatch.failed_items?.length > 0) && (
            <div className="rounded-2xl border border-rose-500/40 bg-rose-950/20 p-4 space-y-2">
              <div className="flex items-center gap-2 text-xs font-bold text-rose-200">
                <AlertTriangle className="h-4 w-4 text-rose-400" />
                <span>
                  Lines Requiring Correction ({bulkBatch.unresolved_count} not added — edit those lines above &amp; click Upload again):
                </span>
              </div>
              <div className="max-h-56 overflow-auto divide-y divide-rose-500/20 text-xs">
                {(bulkBatch.items || [])
                  .filter((it) => !it.resolved)
                  .map((it) => (
                    <div key={it.id} className="py-1.5 flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-mono text-amber-300">Line #{it.row_number}:</span>{' '}
                        <span className="text-white">{it.raw_plate || '(no plate)'} / {it.flat_number || '(no flat)'}</span>
                        <span className="text-rose-300 ml-2">— {it.error_reason}</span>
                      </div>
                      <span className="rounded bg-rose-500/20 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                        {it.validation_status}
                      </span>
                    </div>
                  ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Duplicate Plates Acknowledgment Modal (#4: OK hidden until user picks Replace or Skip) */}
      {bulkBatch?.pending_duplicate_count > 0 && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl border border-amber-500/50 bg-slate-900 p-6 shadow-2xl space-y-4">
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-6 w-6 text-amber-400 shrink-0 mt-0.5" />
              <div>
                <h3 className="text-base font-bold text-white">
                  {bulkBatch.pending_duplicate_count} Duplicate Plate(s) Found in List
                </h3>
                <p className="text-xs text-slate-300 mt-1">
                  Valid new entries ({bulkBatch.imported_count}/{bulkBatch.total_rows}) were already imported. Choose how to handle plates that already exist in your database:
                </p>
              </div>
            </div>

            <div className="max-h-32 overflow-auto rounded-xl border border-slate-800 bg-slate-950 p-3 text-xs space-y-1">
              {(bulkBatch.duplicates || []).slice(0, 15).map((d) => (
                <div key={d.id} className="flex items-center justify-between text-slate-300">
                  <span className="font-mono font-semibold text-amber-300">{d.raw_plate}</span>
                  <span>Flat {d.flat_number || '-'} {d.member_name ? `(${d.member_name})` : ''}</span>
                </div>
              ))}
              {(bulkBatch.duplicates || []).length > 15 && (
                <div className="text-slate-500 text-[11px]">
                  +{(bulkBatch.duplicates || []).length - 15} more duplicate entries...
                </div>
              )}
            </div>

            <div className="space-y-2">
              <label
                className={`flex items-start gap-3 rounded-xl border p-3 cursor-pointer transition ${
                  dupChoice === 'replace'
                    ? 'border-emerald-500 bg-emerald-500/15'
                    : 'border-slate-700 bg-slate-950 hover:border-slate-600'
                }`}
              >
                <input
                  type="radio"
                  name="dupChoice"
                  checked={dupChoice === 'replace'}
                  onChange={() => setDupChoice('replace')}
                  className="mt-1"
                />
                <div>
                  <div className="text-xs font-bold text-white">Option 1: Replace Existing Entries</div>
                  <div className="text-[11px] text-slate-400">
                    Update existing vehicle &amp; flat details with the newly uploaded rows.
                  </div>
                </div>
              </label>

              <label
                className={`flex items-start gap-3 rounded-xl border p-3 cursor-pointer transition ${
                  dupChoice === 'skip'
                    ? 'border-sky-500 bg-sky-500/15'
                    : 'border-slate-700 bg-slate-950 hover:border-slate-600'
                }`}
              >
                <input
                  type="radio"
                  name="dupChoice"
                  checked={dupChoice === 'skip'}
                  onChange={() => setDupChoice('skip')}
                  className="mt-1"
                />
                <div>
                  <div className="text-xs font-bold text-white">Option 2: Skip Duplicates</div>
                  <div className="text-[11px] text-slate-400">
                    Keep existing vehicles unchanged and ignore these duplicate rows.
                  </div>
                </div>
              </label>
            </div>

            {dupChoice && (
              <div className="flex justify-end pt-2">
                <button
                  type="button"
                  disabled={resolvingDup}
                  onClick={handleResolveDuplicates}
                  className="rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 px-5 py-2 text-xs font-bold text-slate-950"
                >
                  {resolvingDup ? 'Applying...' : 'OK — Confirm Choice'}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Vehicle Create/Edit Modal (#14: only Number Plate & Flat Number required) */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-bold text-white">
                {editingId ? 'Edit Vehicle Mapping' : 'Add & Map Vehicle'}
              </h3>
              <button type="button" onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            {modalError && (
              <div className="mb-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                {modalError}
              </div>
            )}
            <form onSubmit={handleSaveVehicle} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Number Plate *</label>
                  <input
                    type="text"
                    required
                    value={form.plate_number}
                    onChange={(e) => setForm({ ...form, plate_number: e.target.value })}
                    placeholder="e.g. GJ01AB1234 or 22BH1234AA"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white font-mono uppercase"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Link Existing Resident (Optional)</label>
                  <select
                    value={form.resident_id}
                    onChange={(e) => {
                      const rid = e.target.value;
                      const found = residents.find((r) => String(r.id) === rid);
                      setForm({
                        ...form,
                        resident_id: rid,
                        ...(found
                          ? {
                              owner_name: found.name || '',
                              flat_number: found.flat_number || form.flat_number,
                              mobile_number: found.mobile_number || '',
                              email: found.email || '',
                            }
                          : {}),
                      });
                    }}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="">-- Enter Flat &amp; Optional Details Below --</option>
                    {residents.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.flat_number ? `Flat ${r.flat_number} — ` : ''}{r.name}{r.mobile_number ? ` (${r.mobile_number})` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Flat Number *</label>
                  <input
                    type="text"
                    required={!form.resident_id}
                    value={form.flat_number}
                    onChange={(e) => setForm({ ...form, flat_number: e.target.value })}
                    placeholder="A-101"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Member Name (Optional)</label>
                  <input
                    type="text"
                    value={form.owner_name}
                    onChange={(e) => setForm({ ...form, owner_name: e.target.value })}
                    placeholder="Defaults to Flat if blank"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Mobile Number (Optional)</label>
                  <input
                    type="text"
                    value={form.mobile_number}
                    onChange={(e) => setForm({ ...form, mobile_number: e.target.value })}
                    placeholder="Optional"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Email (Optional)</label>
                  <input
                    type="email"
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    placeholder="Optional"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Vehicle Type</label>
                  <select
                    value={form.vehicle_type}
                    onChange={(e) => setForm({ ...form, vehicle_type: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="4-Wheeler">4-Wheeler (Car / SUV)</option>
                    <option value="2-Wheeler">2-Wheeler (Bike / Scooter)</option>
                    <option value="3-Wheeler">3-Wheeler (Auto / E-Rickshaw)</option>
                    <option value="Heavy Vehicle">Heavy Vehicle (Truck / Bus / Van)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Company (Optional)</label>
                  <input
                    type="text"
                    value={form.company_name}
                    onChange={(e) => setForm({ ...form, company_name: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950"
                >
                  {saving ? 'Saving...' : 'Save Vehicle'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Resident Profile Modal (#14: Full Name & Vehicle Number required; rest optional) */}
      {resModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-bold text-white">
                {editingResId ? 'Edit Resident Profile' : 'Create Resident Profile'}
              </h3>
              <button type="button" onClick={() => setResModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            {modalError && (
              <div className="mb-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                {modalError}
              </div>
            )}
            <form onSubmit={handleSaveResident} className="space-y-3">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Full Name *</label>
                <input
                  type="text"
                  required
                  value={resForm.name}
                  onChange={(e) => setResForm({ ...resForm, name: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              {!editingResId && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Vehicle / Plate Number *</label>
                    <input
                      type="text"
                      required
                      value={resForm.plate_number}
                      onChange={(e) => setResForm({ ...resForm, plate_number: e.target.value })}
                      placeholder="GJ01AB1234"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white font-mono uppercase"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Vehicle Type</label>
                    <select
                      value={resForm.vehicle_type}
                      onChange={(e) => setResForm({ ...resForm, vehicle_type: e.target.value })}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    >
                      <option value="4-Wheeler">4-Wheeler</option>
                      <option value="2-Wheeler">2-Wheeler</option>
                      <option value="3-Wheeler">3-Wheeler</option>
                      <option value="Heavy Vehicle">Heavy Vehicle</option>
                    </select>
                  </div>
                </div>
              )}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Flat Number (Optional)</label>
                  <input
                    type="text"
                    value={resForm.flat_number}
                    onChange={(e) => setResForm({ ...resForm, flat_number: e.target.value })}
                    placeholder="e.g. A-101"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Mobile Number (Optional)</label>
                  <input
                    type="text"
                    value={resForm.mobile_number}
                    onChange={(e) => setResForm({ ...resForm, mobile_number: e.target.value })}
                    placeholder="Optional"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Email (Optional)</label>
                <input
                  type="email"
                  value={resForm.email}
                  onChange={(e) => setResForm({ ...resForm, email: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Resident App Username</label>
                  <input
                    type="text"
                    value={resForm.app_username}
                    onChange={(e) => setResForm({ ...resForm, app_username: e.target.value })}
                    placeholder="Auto if mobile blank"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">App PIN / Password</label>
                  <input
                    type="text"
                    value={resForm.app_password}
                    onChange={(e) => setResForm({ ...resForm, app_password: e.target.value })}
                    placeholder={editingResId ? 'Leave blank to keep' : 'Default 1234'}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setResModalOpen(false)}
                  className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950"
                >
                  {saving ? 'Saving...' : 'Save Resident'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <PlateHistoryModal plateText={plateHistory} onClose={() => setPlateHistory(null)} />
      <ProgressModal
        open={uploadProgress.open}
        title={uploadProgress.title}
        subtitle={uploadProgress.subtitle}
        percent={uploadProgress.percent}
        statusText={uploadProgress.statusText}
        status={uploadProgress.status}
        errorDetail={uploadProgress.errorDetail}
        onClose={() => setUploadProgress((prev) => ({ ...prev, open: false }))}
      />
    </div>
  );
}
