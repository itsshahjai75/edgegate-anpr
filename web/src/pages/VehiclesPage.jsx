import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Car,
  CheckCircle2,
  Download,
  Edit2,
  FileSpreadsheet,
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
import PlateHistoryModal from '../components/PlateHistoryModal';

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
  flat_number: '',
  mobile_number: '',
  email: '',
  app_username: '',
  app_password: '',
};

export default function VehiclesPage() {
  const [subTab, setSubTab] = useState('vehicles'); // vehicles | residents | bulk
  const [vehicles, setVehicles] = useState([]);
  const [residents, setResidents] = useState([]);
  const [search, setSearch] = useState('');
  const [activeOnly, setActiveOnly] = useState(false);

  // Vehicle modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  // Resident modal
  const [resModalOpen, setResModalOpen] = useState(false);
  const [editingResId, setEditingResId] = useState(null);
  const [resForm, setResForm] = useState(EMPTY_RESIDENT);

  // Bulk Excel upload state
  const [bulkBatch, setBulkBatch] = useState(null);
  const [uploadingBulk, setUploadingBulk] = useState(false);
  const [editingItemId, setEditingItemId] = useState(null);
  const [itemEditDraft, setItemEditDraft] = useState({});
  const [bulkMsg, setBulkMsg] = useState('');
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
    loadVehicles();
    loadResidents();
    loadLatestBatch();
  }, [search, activeOnly]);

  const openCreateVehicle = () => {
    setEditingId(null);
    setForm({
      ...EMPTY_FORM,
      resident_id: residents.length ? String(residents[0].id) : '',
    });
    setError('');
    setModalOpen(true);
  };

  const openEditVehicle = (v) => {
    setEditingId(v.id);
    setForm({
      plate_number: v.plate_number,
      resident_id: v.resident_id ? String(v.resident_id) : '',
      owner_name: v.owner_name,
      flat_number: v.flat_number || '',
      mobile_number: v.mobile_number || '',
      email: v.email || '',
      company_name: v.company_name || '',
      vehicle_type: v.vehicle_type || 'Car',
      notes: v.notes || '',
      is_active: v.is_active,
    });
    setError('');
    setModalOpen(true);
  };

  const handleSaveVehicle = async (e) => {
    e.preventDefault();
    setError('');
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
      setError(err.response?.data?.detail || 'Failed to save vehicle.');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveResident = async (e) => {
    e.preventDefault();
    setError('');
    setSaving(true);
    try {
      const payload = { ...resForm };
      if (!payload.app_password) delete payload.app_password;
      if (editingResId) {
        await api.put(`/api/residents/${editingResId}`, payload);
      } else {
        await api.post('/api/residents', payload);
      }
      setResModalOpen(false);
      await Promise.all([loadResidents(), loadVehicles()]);
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to save resident profile.');
    } finally {
      setSaving(false);
    }
  };

  const handleBulkUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingBulk(true);
    setBulkMsg('');
    setError('');
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await api.post('/api/vehicles/bulk/upload', fd, {
        timeout: 60000,
      });
      setBulkBatch(res.data);
      setBulkMsg(
        `Processed ${res.data.total_rows} rows: ${res.data.imported_count} imported, ${res.data.unresolved_count} flagged for review.`
      );
      await Promise.all([loadVehicles(), loadResidents()]);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Bulk Excel upload failed.');
    } finally {
      setUploadingBulk(false);
      e.target.value = '';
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
              setError('');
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
          { id: 'bulk', label: 'Bulk Excel Upload & Validation', icon: FileSpreadsheet },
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
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
          {error}
        </div>
      )}

      {subTab !== 'bulk' && (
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
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-950/70 text-[11px] uppercase text-slate-400 border-b border-slate-800">
              <tr>
                <th className="px-4 py-3">Plate Number</th>
                <th className="px-4 py-3">Member / Owner</th>
                <th className="px-4 py-3">Flat &amp; Contact</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {vehicles.map((v) => (
                <tr key={v.id} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => setPlateHistory(v.plate_number)}
                      className="font-mono font-bold text-emerald-300 hover:underline"
                    >
                      {v.plate_number}
                    </button>
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-medium text-white">{v.owner_name}</div>
                    {v.company_name && <div className="text-[11px] text-slate-400">{v.company_name}</div>}
                  </td>
                  <td className="px-4 py-3 text-slate-300">
                    <div>{v.flat_number ? `Flat ${v.flat_number}` : '-'}</div>
                    <div className="text-[11px] text-slate-400">
                      {v.mobile_number || ''} {v.email ? `· ${v.email}` : ''}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-slate-300">{v.vehicle_type || 'Car'}</td>
                  <td className="px-4 py-3">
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
                  <td className="px-4 py-3 text-right space-x-1">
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
                    No vehicles found. Add manually or upload a Bulk Excel sheet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* TAB 2: RESIDENT PROFILES */}
      {subTab === 'residents' && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {residents.map((r) => (
            <div key={r.id} className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4 space-y-2">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-white">{r.name}</div>
                  <div className="text-xs text-emerald-300 font-semibold">Flat {r.flat_number}</div>
                </div>
                <div className="flex gap-1">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingResId(r.id);
                      setResForm({
                        name: r.name,
                        flat_number: r.flat_number,
                        mobile_number: r.mobile_number,
                        email: r.email || '',
                        app_username: r.app_username || r.mobile_number,
                        app_password: '',
                      });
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
                <div>Mobile: {r.mobile_number}</div>
                {r.email && <div>Email: {r.email}</div>}
                <div>Resident App Login: <span className="font-mono text-slate-200">{r.app_username || r.mobile_number}</span></div>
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
      )}

      {/* TAB 3: BULK EXCEL TEMPLATE & VALIDATION */}
      {subTab === 'bulk' && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-sm font-bold text-white">Bulk Excel Vehicle &amp; Member Upload</h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Download template, fill Member + Plate details, and upload. Duplicates, wrong plate syntax, or missing fields are automatically flagged as Non-Member for review.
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
                {uploadingBulk ? 'Validating...' : 'Upload Filled Excel (.xlsx)'}
                <input type="file" accept=".xlsx,.xlsm" onChange={handleBulkUpload} className="hidden" />
              </label>
            </div>
          </div>

          {bulkMsg && (
            <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
              {bulkMsg}
            </div>
          )}

          {bulkBatch && (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
                  <div className="text-[11px] text-slate-400">Total Rows</div>
                  <div className="text-xl font-bold text-white">{bulkBatch.total_rows}</div>
                </div>
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3">
                  <div className="text-[11px] text-emerald-300">Imported Members</div>
                  <div className="text-xl font-bold text-emerald-200">{bulkBatch.imported_count}</div>
                </div>
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
                  <div className="text-[11px] text-amber-300">Duplicates</div>
                  <div className="text-xl font-bold text-amber-200">{bulkBatch.duplicate_count}</div>
                </div>
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
                  <div className="text-[11px] text-rose-300">Wrong Syntax</div>
                  <div className="text-xl font-bold text-rose-200">{bulkBatch.invalid_syntax_count}</div>
                </div>
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3">
                  <div className="text-[11px] text-rose-300">Missing Fields</div>
                  <div className="text-xl font-bold text-rose-200">{bulkBatch.missing_fields_count}</div>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-800 bg-slate-900/90 overflow-hidden">
                <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-xs font-bold text-white">
                      Flagged / Non-Member Rows ({bulkBatch.unresolved_count} pending)
                    </h4>
                    <p className="text-[11px] text-slate-400">
                      Edit inline to promote directly to Member, Delete All invalid, or Export to Excel for correction.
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

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-950/70 text-[11px] uppercase text-slate-400 border-b border-slate-800">
                      <tr>
                        <th className="px-3 py-2.5">Row</th>
                        <th className="px-3 py-2.5">Plate</th>
                        <th className="px-3 py-2.5">Member Name</th>
                        <th className="px-3 py-2.5">Flat</th>
                        <th className="px-3 py-2.5">Mobile</th>
                        <th className="px-3 py-2.5">Status / Issue</th>
                        <th className="px-3 py-2.5 text-right">Edit</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800">
                      {(bulkBatch.items || [])
                        .filter((it) => !it.resolved)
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
                              <td className="px-3 py-2.5 text-right">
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
              </div>
            </>
          )}
        </div>
      )}

      {/* Vehicle Create/Edit Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-bold text-white">
                {editingId ? 'Edit Vehicle Mapping' : 'Add & Map Vehicle to Resident'}
              </h3>
              <button type="button" onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveVehicle} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Number Plate *</label>
                  <input
                    type="text"
                    required
                    value={form.plate_number}
                    onChange={(e) => setForm({ ...form, plate_number: e.target.value })}
                    placeholder="MH12AB1234"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white font-mono uppercase"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Link Existing Resident</label>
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
                              owner_name: found.name,
                              flat_number: found.flat_number,
                              mobile_number: found.mobile_number,
                              email: found.email || '',
                            }
                          : {}),
                      });
                    }}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="">-- Enter Resident Details Below --</option>
                    {residents.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.flat_number} — {r.name} ({r.mobile_number})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              {!form.resident_id && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Member Name *</label>
                    <input
                      type="text"
                      required
                      value={form.owner_name}
                      onChange={(e) => setForm({ ...form, owner_name: e.target.value })}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Flat Number *</label>
                    <input
                      type="text"
                      required
                      value={form.flat_number}
                      onChange={(e) => setForm({ ...form, flat_number: e.target.value })}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Mobile Number *</label>
                    <input
                      type="text"
                      required
                      value={form.mobile_number}
                      onChange={(e) => setForm({ ...form, mobile_number: e.target.value })}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Email</label>
                    <input
                      type="email"
                      value={form.email}
                      onChange={(e) => setForm({ ...form, email: e.target.value })}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    />
                  </div>
                </div>
              )}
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

      {/* Resident Profile Modal */}
      {resModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-bold text-white">
                {editingResId ? 'Edit Resident Profile' : 'Create Resident Profile'}
              </h3>
              <button type="button" onClick={() => setResModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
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
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Flat Number *</label>
                  <input
                    type="text"
                    required
                    value={resForm.flat_number}
                    onChange={(e) => setResForm({ ...resForm, flat_number: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Mobile Number *</label>
                  <input
                    type="text"
                    required
                    value={resForm.mobile_number}
                    onChange={(e) => setResForm({ ...resForm, mobile_number: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Email</label>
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
                    placeholder="Defaults to mobile"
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
    </div>
  );
}
