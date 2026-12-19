import React, { useEffect, useState } from 'react';
import { FlaskConical, Play, RotateCcw, Upload } from 'lucide-react';
import api from '../api/client';
import StatusBadge from '../components/StatusBadge';

export default function TestLabPage() {
  const [cameras, setCameras] = useState([]);
  const [cameraId, setCameraId] = useState('');
  const [file, setFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState('');
  const [imgDims, setImgDims] = useState({ w: 1, h: 1 });
  const [applyRois, setApplyRois] = useState(false);
  const [bypassCooldown, setBypassCooldown] = useState(true);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api.get('/api/cameras').then((res) => {
      setCameras(res.data);
      if (res.data.length) {
        setCameraId(String(res.data[0].id));
      }
    });
  }, []);

  const onFileSelect = (selected) => {
    if (!selected) return;
    setFile(selected);
    setResult(null);
    setError('');
    const url = URL.createObjectURL(selected);
    setPreviewUrl(url);
  };

  const runSimulation = async (e) => {
    e.preventDefault();
    if (!file) {
      setError('Please upload a vehicle, plate, or windshield logo photo first.');
      return;
    }
    setError('');
    setRunning(true);
    try {
      const fd = new FormData();
      fd.append('image', file);
      if (cameraId) fd.append('camera_id', cameraId);
      fd.append('apply_rois', applyRois ? 'true' : 'false');
      fd.append('bypass_cooldown', bypassCooldown ? 'true' : 'false');
      const res = await api.post('/api/test/simulate-scan', fd);
      setResult(res.data);
    } catch (err) {
      setError(err.response?.data?.detail || 'Simulation failed.');
    } finally {
      setRunning(false);
    }
  };

  const resetCooldown = async () => {
    if (!cameraId) return;
    await api.post(`/api/test/reset-cooldown/${cameraId}`);
    setError('');
  };

  const bbox = result?.details?.plate_bbox;

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-xl font-bold text-white flex items-center gap-2">
          <FlaskConical className="h-5 w-5 text-emerald-400" />
          Edge AI Test Lab
        </h2>
        <p className="text-xs text-slate-400">
          Upload any car, license plate, or windshield logo photo to run the full AI + Barrier + WebSocket pipeline on demand
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <form
          onSubmit={runSimulation}
          className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4"
        >
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">
              Target Gate / Camera Profile
            </label>
            <div className="flex gap-2">
              <select
                value={cameraId}
                onChange={(e) => setCameraId(e.target.value)}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                {cameras.length === 0 && <option value="">No cameras configured</option>}
                {cameras.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.gate_name})
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={resetCooldown}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-2 text-xs text-slate-200"
                title="Reset cooldown for selected camera"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Reset Cooldown
              </button>
            </div>
          </div>

          <label className="flex flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-700 hover:border-emerald-500/60 bg-slate-950/60 p-6 cursor-pointer transition">
            <Upload className="h-7 w-7 text-emerald-400 mb-2" />
            <span className="text-sm font-medium text-white">
              {file ? file.name : 'Click to upload test image (JPG / PNG)'}
            </span>
            <span className="text-xs text-slate-500 mt-1">
              Works with cropped plates, windshield logos, or full gate photos
            </span>
            <input
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => onFileSelect(e.target.files?.[0])}
            />
          </label>

          <div className="flex flex-wrap gap-4 text-xs text-slate-300">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={applyRois}
                onChange={(e) => setApplyRois(e.target.checked)}
              />
              Crop using Camera ROIs
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={bypassCooldown}
                onChange={(e) => setBypassCooldown(e.target.checked)}
              />
              Bypass Cooldown
            </label>
          </div>

          <button
            type="submit"
            disabled={running || !cameras.length}
            className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 py-2.5 text-sm font-semibold text-slate-950 transition"
          >
            <Play className="h-4 w-4" />
            {running ? 'Running Dual AI Pipeline...' : 'Run Full Gate Simulation'}
          </button>
        </form>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Inspection &amp; Bounding Box Preview</h3>
          {previewUrl ? (
            <div className="relative rounded-xl overflow-hidden border border-slate-800 bg-slate-950 flex items-center justify-center">
              <img
                src={previewUrl}
                alt="Test input"
                onLoad={(e) =>
                  setImgDims({
                    w: e.currentTarget.naturalWidth || 1,
                    h: e.currentTarget.naturalHeight || 1,
                  })
                }
                className="max-h-64 w-auto object-contain"
              />
              {bbox && bbox.length === 4 && !applyRois && (
                <svg
                  viewBox={`0 0 ${imgDims.w} ${imgDims.h}`}
                  className="absolute inset-0 w-full h-full pointer-events-none"
                  preserveAspectRatio="xMidYMid meet"
                >
                  <rect
                    x={bbox[0]}
                    y={bbox[1]}
                    width={bbox[2] - bbox[0]}
                    height={bbox[3] - bbox[1]}
                    fill="none"
                    stroke="#10b981"
                    strokeWidth={Math.max(2, imgDims.w / 180)}
                  />
                </svg>
              )}
            </div>
          ) : (
            <div className="h-48 rounded-xl border border-dashed border-slate-800 bg-slate-950/60 flex items-center justify-center text-xs text-slate-500">
              Upload an image to preview OCR &amp; logo matching
            </div>
          )}

          {result && (
            <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/80 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="text-slate-400">Scan Decision:</span>
                  <StatusBadge value={result.scan_status} />
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-slate-400">Barrier:</span>
                  <StatusBadge value={result.barrier_status} />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-1">
                <div>
                  <span className="text-slate-500">Normalized OCR Text:</span>{' '}
                  <span className="font-mono font-bold text-emerald-300">
                    {result.detected_text || '—'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Matched Company:</span>{' '}
                  <span className="font-semibold text-cyan-300">
                    {result.matched_company || '—'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Confidence:</span>{' '}
                  <span className="text-white font-semibold">
                    {(result.confidence * 100).toFixed(1)}%
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Cooldown Blocked:</span>{' '}
                  <span className="text-white">{result.cooldown_blocked ? 'Yes' : 'No'}</span>
                </div>
              </div>

              {result.details?.logo_scores?.length > 0 && (
                <div className="pt-2 border-t border-slate-800">
                  <div className="text-slate-400 mb-1.5 font-medium">5-Angle Logo Similarity Scores</div>
                  <div className="space-y-1">
                    {result.details.logo_scores.map((ls) => (
                      <div key={ls.company_id} className="flex justify-between">
                        <span className="text-slate-300">{ls.company_name}</span>
                        <span className="font-mono text-emerald-300">
                          {(ls.similarity * 100).toFixed(1)}%
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
