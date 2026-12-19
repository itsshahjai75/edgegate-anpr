import React, { useEffect, useState } from 'react';
import { UserCheck, UserPlus, X } from 'lucide-react';
import api from '../api/client';

export default function MapResidentModal({ plateNumber, onClose, onMapped }) {
  const [residents, setResidents] = useState([]);
  const [mode, setMode] = useState('existing'); // existing | new
  const [selectedResidentId, setSelectedResidentId] = useState('');
  const [vehicleType, setVehicleType] = useState('Car');
  const [name, setName] = useState('');
  const [flatNumber, setFlatNumber] = useState('');
  const [mobileNumber, setMobileNumber] = useState('');
  const [email, setEmail] = useState('');
  const [appPassword, setAppPassword] = useState('1234');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!plateNumber) return;
    api
      .get('/api/residents')
      .then((res) => {
        setResidents(res.data || []);
        if (res.data?.length) {
          setSelectedResidentId(String(res.data[0].id));
          setMode('existing');
        } else {
          setMode('new');
        }
      })
      .catch(() => setMode('new'));
  }, [plateNumber]);

  if (!plateNumber) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setSaving(true);
    try {
      const payload =
        mode === 'existing'
          ? {
              plate_number: plateNumber,
              vehicle_type: vehicleType,
              resident_id: Number(selectedResidentId),
            }
          : {
              plate_number: plateNumber,
              vehicle_type: vehicleType,
              name,
              flat_number: flatNumber,
              mobile_number: mobileNumber,
              email: email || undefined,
              app_password: appPassword || '1234',
            };
      const res = await api.post('/api/residents/map-plate', payload);
      if (onMapped) onMapped(res.data);
      onClose();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to map plate to resident.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h3 className="text-base font-bold text-white">Map Vehicle to Resident Profile</h3>
            <p className="text-xs text-slate-400">
              Plate: <span className="font-mono font-bold text-emerald-300">{plateNumber}</span>
            </p>
          </div>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-white">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-2 mb-4">
          <button
            type="button"
            onClick={() => setMode('existing')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg border py-2 text-xs font-semibold ${
              mode === 'existing'
                ? 'border-emerald-500 bg-emerald-500/15 text-emerald-300'
                : 'border-slate-700 bg-slate-950 text-slate-400'
            }`}
          >
            <UserCheck className="h-4 w-4" />
            Select Existing User ({residents.length})
          </button>
          <button
            type="button"
            onClick={() => setMode('new')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg border py-2 text-xs font-semibold ${
              mode === 'new'
                ? 'border-emerald-500 bg-emerald-500/15 text-emerald-300'
                : 'border-slate-700 bg-slate-950 text-slate-400'
            }`}
          >
            <UserPlus className="h-4 w-4" />
            Create New Resident
          </button>
        </div>

        {error && (
          <div className="mb-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3">
          {mode === 'existing' ? (
            <div>
              <label className="block text-xs text-slate-300 mb-1">Choose Resident (Flat · Name · Mobile)</label>
              <select
                required
                value={selectedResidentId}
                onChange={(e) => setSelectedResidentId(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                {residents.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.flat_number} — {r.name} ({r.mobile_number})
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Member Name *</label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Rahul Sharma"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Flat Number *</label>
                <input
                  type="text"
                  required
                  value={flatNumber}
                  onChange={(e) => setFlatNumber(e.target.value)}
                  placeholder="A-101"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Mobile Number *</label>
                <input
                  type="text"
                  required
                  value={mobileNumber}
                  onChange={(e) => setMobileNumber(e.target.value)}
                  placeholder="9876543210"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Email</label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="member@example.com"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs text-slate-300 mb-1">
                  Resident App PIN / Password (Username = Mobile Number)
                </label>
                <input
                  type="text"
                  value={appPassword}
                  onChange={(e) => setAppPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs text-slate-300 mb-1">Vehicle Type</label>
            <select
              value={vehicleType}
              onChange={(e) => setVehicleType(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            >
              <option value="Car">Car</option>
              <option value="SUV">SUV</option>
              <option value="Bike">Two-Wheeler / Bike</option>
              <option value="Truck">Commercial / Delivery</option>
            </select>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950"
            >
              {saving ? 'Linking...' : 'Save & Link Vehicle'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
