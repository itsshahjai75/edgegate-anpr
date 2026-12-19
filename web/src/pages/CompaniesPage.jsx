import React, { useEffect, useState } from 'react';
import { Building2, CheckCircle, Plus, Trash2, Upload, X } from 'lucide-react';
import api, { buildMediaUrl } from '../api/client';

export default function CompaniesPage() {
  const [companies, setCompanies] = useState([]);
  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');
  const [uploadingId, setUploadingId] = useState(null);

  const loadCompanies = async () => {
    const res = await api.get('/api/companies');
    setCompanies(res.data);
  };

  useEffect(() => {
    loadCompanies();
  }, []);

  const handleCreate = async (e) => {
    e.preventDefault();
    setError('');
    try {
      await api.post('/api/companies', { name, description, is_active: true });
      setName('');
      setDescription('');
      setModalOpen(false);
      await loadCompanies();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to create company.');
    }
  };

  const handleUploadImages = async (companyId, fileList) => {
    if (!fileList || !fileList.length) return;
    setError('');
    setUploadingId(companyId);
    try {
      const formData = new FormData();
      Array.from(fileList).forEach((file) => formData.append('files', file));
      await api.post(`/api/companies/${companyId}/images`, formData);
      await loadCompanies();
    } catch (err) {
      setError(err.response?.data?.detail || 'Image upload failed (max 5 per company).');
    } finally {
      setUploadingId(null);
    }
  };

  const handleDeleteImage = async (companyId, imageId) => {
    await api.delete(`/api/companies/${companyId}/images/${imageId}`);
    await loadCompanies();
  };

  const handleDeleteCompany = async (companyId) => {
    await api.delete(`/api/companies/${companyId}`);
    await loadCompanies();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white">5-Angle Company Windshield Logos</h2>
          <p className="text-xs text-slate-400">
            Upload up to 5 reference angles/lighting variations per company — embeddings pre-compute automatically
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setError('');
            setModalOpen(true);
          }}
          className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-sm font-semibold text-slate-950"
        >
          <Plus className="h-4 w-4" />
          Add Company
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}

      {companies.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-700 bg-slate-900/40 p-10 text-center">
          <Building2 className="h-8 w-8 text-slate-500 mx-auto mb-2" />
          <p className="text-sm text-slate-300 font-medium">No companies added yet</p>
          <p className="text-xs text-slate-500 mt-1">
            Add a company and upload up to 5 windshield logo angles for automatic gate opening.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {companies.map((comp) => (
            <div
              key={comp.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-base font-bold text-white">{comp.name}</h3>
                  <p className="text-xs text-slate-400">
                    {comp.description || 'Authorized Fleet Partner'} · {comp.image_count}/5 logo angles stored
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {comp.image_count < 5 && (
                    <label className="cursor-pointer inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 px-3 py-1.5 text-xs font-semibold text-emerald-300 transition">
                      <Upload className="h-3.5 w-3.5" />
                      {uploadingId === comp.id ? 'Embedding...' : `Upload Logos (${5 - comp.image_count} left)`}
                      <input
                        type="file"
                        accept="image/*"
                        multiple
                        className="hidden"
                        onChange={(e) => {
                          handleUploadImages(comp.id, e.target.files);
                          e.target.value = '';
                        }}
                      />
                    </label>
                  )}
                  <button
                    type="button"
                    onClick={() => handleDeleteCompany(comp.id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-500/15"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Delete
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                {[0, 1, 2, 3, 4].map((slot) => {
                  const img = comp.images.find((i) => i.slot_index === slot) || comp.images[slot];
                  if (!img) {
                    return (
                      <div
                        key={slot}
                        className="rounded-xl border border-dashed border-slate-800 bg-slate-950/60 aspect-square flex flex-col items-center justify-center text-xs text-slate-600"
                      >
                        Slot {slot + 1}
                      </div>
                    );
                  }
                  return (
                    <div
                      key={img.id}
                      className="group relative rounded-xl border border-slate-700 bg-slate-950 overflow-hidden aspect-square"
                    >
                      <img
                        src={buildMediaUrl(img.file_url)}
                        alt={img.filename}
                        className="w-full h-full object-contain p-1"
                      />
                      <div className="absolute inset-x-0 bottom-0 bg-slate-950/85 px-2 py-1 flex items-center justify-between text-[10px]">
                        <span className="text-slate-300 truncate">{img.angle_label || `Angle ${slot + 1}`}</span>
                        {img.has_embedding && (
                          <CheckCircle className="h-3 w-3 text-emerald-400 shrink-0" title="Embedding Ready" />
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDeleteImage(comp.id, img.id)}
                        className="absolute top-1.5 right-1.5 rounded-md bg-rose-600/90 hover:bg-rose-500 p-1 text-white opacity-0 group-hover:opacity-100 transition"
                        title="Remove image"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-bold text-white">Add Company Profile</h3>
              <button type="button" onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-3">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Company Name</label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Acme Logistics Pvt Ltd"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Description</label>
                <input
                  type="text"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Delivery fleet windshield emblem"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div className="pt-2 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950"
                >
                  Create Company
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
