import React, { useEffect, useRef, useState } from 'react';
import {
  Camera,
  Crop,
  DoorClosed,
  DoorOpen,
  Edit2,
  Eye,
  PauseCircle,
  PlayCircle,
  Plus,
  RefreshCw,
  ShieldOff,
  Trash2,
  Wifi,
  X,
} from 'lucide-react';
import api, { buildMediaUrl, formatDateTime } from '../api/client';
import SmoothCameraFeed from '../components/SmoothCameraFeed';
import StatusBadge from '../components/StatusBadge';
import { appToast } from '../components/ToastProvider';

const CAM_CREDS_STORAGE_KEY = 'edgegate_saved_camera_creds_v1';

const EMPTY_CAM = {
  name: '',
  source_url: 'rtsp://admin:password@192.168.1.200:554/cam/realmonitor?channel=1&subtype=1',
  gate_name: 'Main Gate',
  camera_type: 'ENTRY',
  speed_profile: 'HIGH_SPEED_25KMH',
  stream_mode: 'AUTO_BEST',
  windshield_enabled: false,
  is_active: true,
  plate_confidence_threshold: 0.5,
  logo_confidence_threshold: 0.72,
  cooldown_seconds: 5,
  barrier_driver: 'NONE',
  barrier_config: {},
};

function safeDecode(val) {
  try {
    return decodeURIComponent(String(val || ''));
  } catch {
    return String(val || '');
  }
}

function humanizeRtspUrl(url) {
  const raw = String(url || '').trim();
  if (!raw.toLowerCase().startsWith('rtsp://') || !raw.includes('%')) return raw;
  const body = raw.slice(7);
  const slashIdx = body.indexOf('/');
  const authority = slashIdx === -1 ? body : body.slice(0, slashIdx);
  const path = slashIdx === -1 ? '' : body.slice(slashIdx + 1);
  const lastAt = authority.lastIndexOf('@');
  if (lastAt === -1) return raw;
  const userInfo = authority.slice(0, lastAt);
  const hostPart = authority.slice(lastAt + 1);
  return `rtsp://${safeDecode(userInfo)}@${hostPart}${path ? `/${path}` : ''}`;
}

function buildRtspUrl({ brand = 'cpplus_sub', ip = '192.168.1.200', port = '554', user = 'admin', pass = '', channel = 1 }) {
  const cleanIp = String(ip || '192.168.1.200').trim();
  const cleanUser = safeDecode(String(user || '').trim());
  const cleanPass = safeDecode(String(pass || ''));
  const ch = Math.max(1, Number(channel) || 1);
  let path = `cam/realmonitor?channel=${ch}&subtype=1`;
  if (brand === 'cpplus_main') path = `cam/realmonitor?channel=${ch}&subtype=0`;
  else if (brand === 'hik_sub') path = `Streaming/Channels/${ch}02`;
  else if (brand === 'hik_main') path = `Streaming/Channels/${ch}01`;
  // Keep @ readable in UI; backend resolve_capture_source safely encodes '@' internally
  const auth = cleanUser
    ? `${cleanUser}${cleanPass ? `:${cleanPass}` : ''}@`
    : '';
  return `rtsp://${auth}${cleanIp}:${port || '554'}/${path}`;
}

function parseRtspSourceUrl(rawUrl) {
  const raw = String(rawUrl || '').trim();
  if (!raw.toLowerCase().startsWith('rtsp://')) {
    return null;
  }
  const body = raw.slice(7);
  const slashIdx = body.indexOf('/');
  const authority = slashIdx === -1 ? body : body.slice(0, slashIdx);
  const path = slashIdx === -1 ? '' : body.slice(slashIdx + 1);
  const lastAt = authority.lastIndexOf('@');
  let hostPart = authority;
  let user = 'admin';
  let pass = '';
  if (lastAt !== -1) {
    const userInfo = authority.slice(0, lastAt);
    hostPart = authority.slice(lastAt + 1);
    const colonIdx = userInfo.indexOf(':');
    if (colonIdx !== -1) {
      user = safeDecode(userInfo.slice(0, colonIdx));
      pass = safeDecode(userInfo.slice(colonIdx + 1));
    } else {
      user = safeDecode(userInfo);
    }
  }
  const hostParts = hostPart.split(':');
  const ip = hostParts[0] || '192.168.1.200';
  const port = hostParts[1] || '554';

  let brand = 'cpplus_sub';
  let channel = 1;
  const dahuaMatch = path.match(/channel=(\d+)(?:&subtype=(\d+))?/i);
  const hikMatch = path.match(/Streaming\/Channels\/(\d+)(\d{2})/i);
  if (dahuaMatch) {
    channel = Number(dahuaMatch[1]) || 1;
    brand = dahuaMatch[2] === '0' ? 'cpplus_main' : 'cpplus_sub';
  } else if (hikMatch) {
    channel = Number(hikMatch[1]) || 1;
    brand = hikMatch[2] === '01' ? 'hik_main' : 'hik_sub';
  }

  return { ip, port, user, pass, path, brand, channel };
}

function loadSavedCameraCreds(camerasList = []) {
  try {
    const raw = localStorage.getItem(CAM_CREDS_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && parsed.ip) return parsed;
    }
  } catch {
    // ignore storage errors
  }
  for (const cam of camerasList || []) {
    const parsed = parseRtspSourceUrl(cam.source_url);
    if (parsed && parsed.ip) return parsed;
  }
  return { ip: '192.168.1.200', port: '554', user: 'admin', pass: '', brand: 'cpplus_sub', channel: 1 };
}

function saveCameraCreds(creds) {
  try {
    if (!creds?.ip) return;
    localStorage.setItem(
      CAM_CREDS_STORAGE_KEY,
      JSON.stringify({
        ip: creds.ip,
        port: creds.port || '554',
        user: creds.user || 'admin',
        pass: creds.pass || '',
        brand: creds.brand || 'cpplus_sub',
      })
    );
  } catch {
    // ignore
  }
}

function parseTargets(raw) {
  return String(raw || '')
    .split(/[\n,;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function CamerasPage({ serviceStatus }) {
  const [cameras, setCameras] = useState([]);
  const [camStatuses, setCamStatuses] = useState({});
  const [availablePorts, setAvailablePorts] = useState([]);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_CAM);
  const [httpRelayUrls, setHttpRelayUrls] = useState('');
  const [httpCloseUrls, setHttpCloseUrls] = useState('');
  const [httpUsername, setHttpUsername] = useState('');
  const [httpPassword, setHttpPassword] = useState('');
  const [usbPortsText, setUsbPortsText] = useState('');
  const [relayPolicy, setRelayPolicy] = useState('ANY');
  const [reverseSensorUrl, setReverseSensorUrl] = useState('');
  const [nvrBrand, setNvrBrand] = useState('cpplus_sub');
  const [nvrIp, setNvrIp] = useState('192.168.1.200');
  const [nvrChannel, setNvrChannel] = useState(1);
  const [nvrUser, setNvrUser] = useState('admin');
  const [nvrPass, setNvrPass] = useState('');
  const [testResults, setTestResults] = useState({});
  const [modalPreviewLive, setModalPreviewLive] = useState(false);
  const [modalProbe, setModalProbe] = useState(null);
  const [modalBarrierTest, setModalBarrierTest] = useState(null);
  const [testingBarrier, setTestingBarrier] = useState(false);
  const [cardBarrierResults, setCardBarrierResults] = useState({});
  const [discovery, setDiscovery] = useState(null);
  const [discovering, setDiscovering] = useState(false);
  const [checkingAll, setCheckingAll] = useState(false);
  const [togglingId, setTogglingId] = useState(null);
  const [liveCardIds, setLiveCardIds] = useState({});
  const [snapTickMap, setSnapTickMap] = useState({});
  const [disablingBarriers, setDisablingBarriers] = useState(false);
  const [roiCam, setRoiCam] = useState(null);
  const [plateRoi, setPlateRoi] = useState({ x: 0.1, y: 0.5, w: 0.8, h: 0.4 });
  const [windRoi, setWindRoi] = useState({ x: 0.2, y: 0.1, w: 0.6, h: 0.35 });
  const [windshieldEnabledRoi, setWindshieldEnabledRoi] = useState(false);
  const [activeRoiTarget, setActiveRoiTarget] = useState('plate');
  const [dragStart, setDragStart] = useState(null);
  const [error, setError] = useState('');
  const roiStageRef = useRef(null);

  const loadCameras = async () => {
    const [camRes, stRes, portRes] = await Promise.all([
      api.get('/api/cameras'),
      api.get('/api/cameras/status/all').catch(() => ({ data: [] })),
      api.get('/api/system/ports').catch(() => ({ data: { serial_ports: [] } })),
    ]);
    setCameras(camRes.data);
    const map = {};
    (stRes.data || []).forEach((s) => {
      map[s.camera_id] = s;
    });
    setCamStatuses(map);
    setAvailablePorts(portRes.data?.serial_ports || []);
  };

  useEffect(() => {
    loadCameras();
    const onSync = (e) => {
      const d = e.detail || {};
      if (d.domain === 'cameras' || d.domain === 'settings' || d.domain === 'service' || d.event === 'settings_updated') {
        loadCameras();
      }
    };
    window.addEventListener('edgegate:sync', onSync);
    return () => window.removeEventListener('edgegate:sync', onSync);
  }, []);

  const runAutoDiscover = async (applyDefaults = false) => {
    setDiscovering(true);
    try {
      const res = await api.get('/api/system/auto-discover', {
        params: { include_webcams: true, include_lan: true },
      });
      setDiscovery(res.data);
      setAvailablePorts(res.data?.usb_ports || []);
      if (applyDefaults) {
        const d = res.data;
        if (d.recommended_usb_port) setUsbPortsText(d.recommended_usb_port);
        if (d.recommended_http_relay_url) setHttpRelayUrls(d.recommended_http_relay_url);
        const lanIp = d.lan_cameras?.[0]?.ip;
        if (lanIp && (!nvrIp || nvrIp === '192.168.1.200')) {
          setNvrIp(lanIp);
          setForm((prev) => ({
            ...prev,
            source_url: buildRtspUrl({
              brand: nvrBrand,
              ip: lanIp,
              user: nvrUser,
              pass: nvrPass,
              channel: nvrChannel,
            }),
          }));
        } else if (!lanIp && d.webcams?.[0]?.source_url && nvrIp === '192.168.1.200' && !nvrPass) {
          setForm((prev) => ({
            ...prev,
            source_url: d.webcams[0].source_url,
          }));
        }
      }
    } finally {
      setDiscovering(false);
    }
  };

  const updateNvrField = (patch) => {
    const nextBrand = patch.brand !== undefined ? patch.brand : nvrBrand;
    const nextIp = patch.ip !== undefined ? patch.ip : nvrIp;
    const nextChannel = patch.channel !== undefined ? patch.channel : nvrChannel;
    const nextUser = patch.user !== undefined ? patch.user : nvrUser;
    const nextPass = patch.pass !== undefined ? patch.pass : nvrPass;

    if (patch.brand !== undefined) setNvrBrand(nextBrand);
    if (patch.ip !== undefined) setNvrIp(nextIp);
    if (patch.channel !== undefined) setNvrChannel(nextChannel);
    if (patch.user !== undefined) setNvrUser(nextUser);
    if (patch.pass !== undefined) setNvrPass(nextPass);

    setForm((prev) => ({
      ...prev,
      source_url: buildRtspUrl({
        brand: nextBrand,
        ip: nextIp,
        user: nextUser,
        pass: nextPass,
        channel: nextChannel,
      }),
    }));
  };

  const openCreate = () => {
    const saved = loadSavedCameraCreds(cameras);
    const usedChannels = cameras
      .map((c) => parseRtspSourceUrl(c.source_url)?.channel)
      .filter((n) => typeof n === 'number' && n > 0);
    const nextCh = usedChannels.length ? Math.max(...usedChannels) + 1 : 1;
    const nextBrand = saved.brand || 'cpplus_sub';
    const nextIp = saved.ip || '192.168.1.200';
    const nextUser = saved.user || 'admin';
    const nextPass = saved.pass || '';
    const autoUrl = buildRtspUrl({
      brand: nextBrand,
      ip: nextIp,
      port: saved.port || '554',
      user: nextUser,
      pass: nextPass,
      channel: nextCh,
    });

    setEditingId(null);
    setNvrBrand(nextBrand);
    setNvrIp(nextIp);
    setNvrChannel(nextCh);
    setNvrUser(nextUser);
    setNvrPass(nextPass);
    setForm({
      ...EMPTY_CAM,
      name: cameras.length ? `Gate Camera ${cameras.length + 1}` : 'Main Gate Camera',
      source_url: autoUrl,
      stream_mode: 'AUTO_BEST',
      windshield_enabled: false,
      barrier_driver: 'NONE',
    });
    setHttpRelayUrls('http://192.168.1.241:1880/relay/edgegate?turn=on');
    setHttpCloseUrls('');
    setHttpUsername(nextUser);
    setHttpPassword(nextPass);
    setUsbPortsText(availablePorts?.[0]?.device || '');
    setRelayPolicy('ANY');
    setReverseSensorUrl('');
    setModalProbe(null);
    setModalBarrierTest(null);
    setModalPreviewLive(false);
    setError('');
    setModalOpen(true);
  };

  const openEdit = (cam) => {
    const cfg = cam.barrier_config || {};
    const parsedRtsp = parseRtspSourceUrl(cam.source_url);
    const saved = loadSavedCameraCreds(cameras);
    const existingHttp =
      Array.isArray(cfg.http_open_urls) && cfg.http_open_urls.length
        ? cfg.http_open_urls.join('\n')
        : cfg.http_open_url || cfg.http_relay_url || '';
    const existingClose =
      Array.isArray(cfg.http_close_urls) && cfg.http_close_urls.length
        ? cfg.http_close_urls.join('\n')
        : cfg.http_close_url || '';
    const existingUsb =
      Array.isArray(cfg.usb_ports) && cfg.usb_ports.length
        ? cfg.usb_ports.join(', ')
        : cfg.serial_port || availablePorts?.[0]?.device || '';

    setEditingId(cam.id);
    if (parsedRtsp) {
      setNvrBrand(parsedRtsp.brand);
      setNvrIp(parsedRtsp.ip);
      setNvrChannel(parsedRtsp.channel);
      setNvrUser(parsedRtsp.user || saved.user || 'admin');
      setNvrPass(parsedRtsp.pass || saved.pass || '');
    } else {
      setNvrBrand(saved.brand || 'cpplus_sub');
      setNvrIp(saved.ip || '192.168.1.200');
      setNvrChannel(1);
      setNvrUser(saved.user || 'admin');
      setNvrPass(saved.pass || '');
    }
    setForm({
      name: cam.name,
      source_url: humanizeRtspUrl(cam.source_url),
      gate_name: cam.gate_name,
      camera_type: cam.camera_type || 'ENTRY',
      speed_profile: cam.speed_profile || 'HIGH_SPEED_25KMH',
      stream_mode: cam.stream_mode || 'AUTO_BEST',
      windshield_enabled: Boolean(cam.windshield_enabled),
      is_active: cam.is_active,
      plate_confidence_threshold: cam.plate_confidence_threshold,
      logo_confidence_threshold: cam.logo_confidence_threshold,
      cooldown_seconds: cam.cooldown_seconds,
      barrier_driver: cam.barrier_driver || 'NONE',
      barrier_config: cfg,
    });
    setHttpRelayUrls(existingHttp);
    setHttpCloseUrls(existingClose === existingHttp ? '' : existingClose);
    setHttpUsername(cfg.http_username || parsedRtsp?.user || '');
    setHttpPassword(cfg.http_password || parsedRtsp?.pass || '');
    setUsbPortsText(existingUsb);
    setRelayPolicy(cfg.relay_policy || cfg.dual_policy || 'ANY');
    setReverseSensorUrl(cfg.reverse_sensor_url || '');
    setModalProbe(null);
    setModalBarrierTest(null);
    setModalPreviewLive(false);
    setError('');
    setModalOpen(true);
  };

  const applyCameraRelayPreset = () => {
    const raw = (form.source_url || '').trim();
    const afterScheme = raw.includes('://') ? raw.split('://', 2)[1] : raw;
    const authority = afterScheme.split('/')[0] || '';
    const lastAt = authority.lastIndexOf('@');
    let host = authority;
    let user = '';
    let pass = '';
    if (lastAt !== -1) {
      const userInfo = authority.slice(0, lastAt);
      host = authority.slice(lastAt + 1);
      const colonIdx = userInfo.indexOf(':');
      if (colonIdx !== -1) {
        user = decodeURIComponent(userInfo.slice(0, colonIdx));
        pass = decodeURIComponent(userInfo.slice(colonIdx + 1));
      } else {
        user = decodeURIComponent(userInfo);
      }
    }
    const camIp = host.split(':')[0] || '192.168.1.248';
    setHttpRelayUrls(
      `http://${camIp}/cpapi/configManager.cgi?action=setConfig&AlarmOut[0].Mode=1`
    );
    setHttpCloseUrls(
      `http://${camIp}/cpapi/configManager.cgi?action=setConfig&AlarmOut[0].Mode=2`
    );
    if (user) setHttpUsername(user);
    if (pass) setHttpPassword(pass);
  };

  const buildBarrierConfig = () => {
    const httpList = parseTargets(httpRelayUrls);
    const closeList = parseTargets(httpCloseUrls);
    const effectiveClose = closeList.length ? closeList : [];
    const usbList = parseTargets(usbPortsText);
    const httpAuthFields = {
      ...(httpUsername.trim() ? { http_username: httpUsername.trim() } : {}),
      ...(httpPassword ? { http_password: httpPassword, http_auth_type: 'auto' } : {}),
    };

    const barrierConfig =
      form.barrier_driver === 'USB_AND_HTTP'
        ? {
            http_open_urls: httpList,
            ...(effectiveClose.length ? { http_close_urls: effectiveClose, http_close_url: effectiveClose[0] } : {}),
            http_open_url: httpList[0] || '',
            ...httpAuthFields,
            usb_ports: usbList,
            serial_port: usbList[0] || '',
            pulse_seconds: 1.0,
            relay_policy: relayPolicy,
            dual_policy: relayPolicy,
          }
        : form.barrier_driver === 'HTTP_RELAY'
        ? {
            http_open_urls: httpList,
            ...(effectiveClose.length ? { http_close_urls: effectiveClose, http_close_url: effectiveClose[0] } : {}),
            http_open_url: httpList[0] || '',
            ...httpAuthFields,
            relay_policy: relayPolicy,
          }
        : form.barrier_driver === 'USB_RELAY'
        ? {
            usb_ports: usbList,
            serial_port: usbList[0] || 'COM17',
            pulse_seconds: 1.0,
            relay_policy: relayPolicy,
          }
        : {};

    if (reverseSensorUrl.trim()) {
      barrierConfig.reverse_sensor_url = reverseSensorUrl.trim();
    }
    return barrierConfig;
  };

  const handleTestBarrierModal = async (action = 'open') => {
    setTestingBarrier(true);
    setModalBarrierTest(null);
    try {
      const res = await api.post('/api/barrier/test', {
        action,
        barrier_driver: form.barrier_driver,
        barrier_config: buildBarrierConfig(),
        camera_id: editingId || 0,
      });
      setModalBarrierTest(res.data);
    } catch (err) {
      setModalBarrierTest({
        accepted: false,
        status: 'ERROR',
        action: action.toUpperCase(),
        error: err.response?.data?.detail || err.message || 'Failed to test boom barrier API.',
        driver_results: [],
      });
    } finally {
      setTestingBarrier(false);
    }
  };

  const handleTestCardBarrier = async (cam, action = 'cycle') => {
    const label = action === 'cycle' ? 'Open -> Close Cycle' : action.toUpperCase();
    setCardBarrierResults((prev) => ({
      ...prev,
      [cam.id]: { testing: true, label },
    }));
    try {
      if (action === 'cycle') {
        const resOpen = await api.post(
          '/api/barrier/test',
          {
            action: 'open',
            barrier_driver: cam.barrier_driver,
            barrier_config: cam.barrier_config || {},
            camera_id: cam.id,
          },
          { silentToast: true }
        );
        if (!resOpen.data?.accepted) {
          setCardBarrierResults((prev) => ({ ...prev, [cam.id]: resOpen.data }));
          appToast.error(
            `${cam.name}: Barrier Open failed`,
            resOpen.data?.error || 'Relay rejected OPEN command',
            8500
          );
          return;
        }
        await new Promise((r) => setTimeout(r, 1100));
        const resClose = await api.post(
          '/api/barrier/test',
          {
            action: 'close',
            barrier_driver: cam.barrier_driver,
            barrier_config: cam.barrier_config || {},
            camera_id: cam.id,
          },
          { silentToast: true }
        );
        const combinedResults = [
          ...(resOpen.data?.driver_results || []).map((r) => ({ ...r, detail: `OPEN: ${r.detail}` })),
          ...(resClose.data?.driver_results || []).map((r) => ({ ...r, detail: `CLOSE: ${r.detail}` })),
        ];
        const okBoth = Boolean(resOpen.data?.accepted && resClose.data?.accepted);
        const finalPayload = {
          accepted: okBoth,
          status: okBoth ? 'CYCLE_OK' : 'ERROR',
          error: resClose.data?.error || '',
          driver_results: combinedResults,
        };
        setCardBarrierResults((prev) => ({ ...prev, [cam.id]: finalPayload }));
        if (okBoth) {
          appToast.success(`${cam.name}: Barrier Open & Close verified`, `${cam.barrier_driver} cycle succeeded.`);
        } else {
          appToast.error(`${cam.name}: Barrier Close failed`, resClose.data?.error || 'Check close API/relay', 8500);
        }
        return;
      }

      const res = await api.post('/api/barrier/test', {
        action,
        barrier_driver: cam.barrier_driver,
        barrier_config: cam.barrier_config || {},
        camera_id: cam.id,
      });
      setCardBarrierResults((prev) => ({ ...prev, [cam.id]: res.data }));
    } catch (err) {
      const msg = err.response?.data?.detail || err.message || 'Barrier test failed';
      setCardBarrierResults((prev) => ({
        ...prev,
        [cam.id]: {
          accepted: false,
          status: 'ERROR',
          error: msg,
          driver_results: [],
        },
      }));
      appToast.error(`${cam.name}: Barrier test failed`, msg, 8500);
    }
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setError('');
    const barrierConfig = buildBarrierConfig();

    const payload = {
      ...form,
      plate_confidence_threshold: Number(form.plate_confidence_threshold),
      logo_confidence_threshold: Number(form.logo_confidence_threshold),
      cooldown_seconds: Number(form.cooldown_seconds),
      barrier_config: barrierConfig,
    };
    try {
      const parsed = parseRtspSourceUrl(payload.source_url);
      if (parsed && parsed.ip) {
        saveCameraCreds(parsed);
      } else if (nvrIp) {
        saveCameraCreds({ ip: nvrIp, user: nvrUser, pass: nvrPass, brand: nvrBrand });
      }
      if (editingId) {
        await api.put(`/api/cameras/${editingId}`, payload);
      } else {
        await api.post('/api/cameras', payload);
      }
      setModalOpen(false);
      await loadCameras();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to save camera.');
    }
  };

  const handleDisableAllBarriers = async () => {
    setDisablingBarriers(true);
    try {
      await Promise.all(
        cameras
          .filter((c) => c.barrier_driver && c.barrier_driver !== 'NONE')
          .map((c) => api.put(`/api/cameras/${c.id}`, { barrier_driver: 'NONE' }))
      );
      await api.put('/api/settings', { barrier_mode: 'NONE', simulation_mode: false }).catch(() => {});
      await loadCameras();
    } finally {
      setDisablingBarriers(false);
    }
  };

  const handleToggle = async (id) => {
    setTogglingId(id);
    try {
      await api.patch(`/api/cameras/${id}/toggle`);
      await loadCameras();
    } finally {
      setTogglingId(null);
    }
  };

  const handleCheckAll = async () => {
    setCheckingAll(true);
    const tid = appToast.progress(null, 'Checking all camera streams...', 'Testing RTSP / HTTP / webcam connectivity', 25);
    try {
      const res = await api.post('/api/cameras/check-all', {}, { silentToast: true });
      const list = res.data?.cameras || [];
      const map = {};
      list.forEach((s) => {
        map[s.camera_id] = s;
      });
      setCamStatuses(map);
      const online = list.filter((s) => s.status === 'ONLINE').length;
      appToast.update(tid, {
        type: online === list.length ? 'success' : 'warning',
        title: 'Camera health check done',
        message: `${online}/${list.length} cameras ONLINE`,
        progress: 100,
      });
    } catch (err) {
      appToast.update(tid, {
        type: 'error',
        title: 'Camera check failed',
        message: err?.response?.data?.detail || err?.message || 'Unable to probe cameras',
        duration: 8500,
      });
    } finally {
      setCheckingAll(false);
    }
  };

  const handleTest = async (id) => {
    const res = await api.post(`/api/cameras/${id}/test`);
    setTestResults((prev) => ({ ...prev, [id]: res.data }));
  };

  const handleDelete = async (id) => {
    await api.delete(`/api/cameras/${id}`);
    await loadCameras();
  };

  const openRoiEditor = (cam) => {
    setRoiCam(cam);
    setPlateRoi(cam.plate_roi);
    setWindRoi(cam.windshield_roi);
    setWindshieldEnabledRoi(Boolean(cam.windshield_enabled));
    setActiveRoiTarget('plate');
  };

  const getRelCoords = (evt) => {
    const rect = roiStageRef.current.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (evt.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (evt.clientY - rect.top) / rect.height));
    return { x, y };
  };

  const onMouseDownStage = (evt) => {
    if (!roiStageRef.current) return;
    setDragStart(getRelCoords(evt));
  };

  const onMouseUpStage = (evt) => {
    if (!dragStart || !roiStageRef.current) return;
    const end = getRelCoords(evt);
    const box = {
      x: Number(Math.min(dragStart.x, end.x).toFixed(3)),
      y: Number(Math.min(dragStart.y, end.y).toFixed(3)),
      w: Number(Math.max(0.05, Math.abs(end.x - dragStart.x)).toFixed(3)),
      h: Number(Math.max(0.05, Math.abs(end.y - dragStart.y)).toFixed(3)),
    };
    if (activeRoiTarget === 'plate') {
      setPlateRoi(box);
    } else {
      setWindRoi(box);
    }
    setDragStart(null);
  };

  const saveRoi = async () => {
    if (!roiCam) return;
    await api.patch(`/api/cameras/${roiCam.id}/roi`, {
      plate_roi: plateRoi,
      windshield_roi: windRoi,
    });
    if (Boolean(roiCam.windshield_enabled) !== Boolean(windshieldEnabledRoi)) {
      await api.put(`/api/cameras/${roiCam.id}`, {
        windshield_enabled: Boolean(windshieldEnabledRoi),
      });
    }
    setRoiCam(null);
    await loadCameras();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white">Cameras, Gates &amp; Live Vision</h2>
          <p className="text-xs text-slate-400">
            Supports 2+ cameras per shared barrier, 2+ HTTP/USB relays (Either/Or), 1-click Pause/Enable, and 15-min auto health audit
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {cameras.some((c) => c.barrier_driver && c.barrier_driver !== 'NONE') && (
            <button
              type="button"
              disabled={disablingBarriers}
              onClick={handleDisableAllBarriers}
              title="Set all cameras to Monitor Only so EdgeGate never triggers vendor boom barriers"
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20 px-3 py-2 text-xs font-semibold text-amber-200"
            >
              <ShieldOff className="h-3.5 w-3.5" />
              {disablingBarriers ? 'Disabling...' : 'Disable Barriers (Monitor Only)'}
            </button>
          )}
          <button
            type="button"
            disabled={checkingAll}
            onClick={handleCheckAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 hover:bg-sky-500/20 px-3 py-2 text-xs font-semibold text-sky-300"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${checkingAll ? 'animate-spin' : ''}`} />
            Check All Status (15m Audit)
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-sm font-semibold text-slate-950"
          >
            <Plus className="h-4 w-4" />
            Add Camera
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {cameras.map((cam) => {
          const probe = testResults[cam.id];
          const live = camStatuses[cam.id] || {};
          const servicePaused = serviceStatus && serviceStatus.service_enabled === false;
          const statusLabel = servicePaused
            ? 'SERVICE_PAUSED'
            : !cam.is_active
            ? 'PAUSED'
            : live.status || 'ONLINE';
          const isLiveCard = Boolean(liveCardIds[cam.id]);
          const snapTick = snapTickMap[cam.id] || 0;
          const snapshotSrc = buildMediaUrl(`/api/cameras/${cam.id}/snapshot?overlay=true`);

          return (
            <div
              key={cam.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 space-y-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-base font-bold text-white flex items-center gap-2">
                    <Camera className="h-4 w-4 text-emerald-400" />
                    {cam.name}
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Gate: {cam.gate_name} · Barrier:{' '}
                    {cam.barrier_driver === 'NONE' ? 'Disabled (Monitor Only)' : cam.barrier_driver} · Cooldown: {cam.cooldown_seconds}s
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge value={statusLabel} />
                </div>
              </div>

              {/* Zero-Flicker Double-Buffered Camera Feed */}
              <div className="relative aspect-video rounded-xl overflow-hidden bg-slate-950 border border-slate-800 flex items-center justify-center">
                <SmoothCameraFeed
                  src={snapshotSrc}
                  alt={`${cam.name} preview`}
                  live={isLiveCard}
                  refreshTick={snapTick}
                  intervalMs={240}
                  ecoIntervalMs={2800}
                  fallbackLabel={`${cam.name} standby — click Watch Live or Test`}
                />
                <span className="absolute top-2 left-2 rounded bg-slate-950/85 border border-slate-700 px-2 py-0.5 text-[10px] font-mono text-slate-300">
                  {isLiveCard ? 'LIVE (FLICKER-FREE)' : 'ECO SNAPSHOT'} {live.resolution ? `· ${live.resolution}` : ''} {live.fps ? `· ${live.fps} FPS` : ''}
                </span>
                <div className="absolute top-2 right-2 flex items-center gap-1.5">
                  {!isLiveCard && (
                    <button
                      type="button"
                      onClick={() =>
                        setSnapTickMap((prev) => ({ ...prev, [cam.id]: (prev[cam.id] || 0) + 1 }))
                      }
                      className="inline-flex items-center gap-1 rounded bg-slate-950/85 border border-slate-700 hover:border-slate-500 px-2 py-1 text-[10px] font-semibold text-slate-200"
                      title="Refresh latest frame without opening heavy video stream"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Snap
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      setLiveCardIds((prev) => ({ ...prev, [cam.id]: !prev[cam.id] }))
                    }
                    className={`inline-flex items-center gap-1 rounded border px-2 py-1 text-[10px] font-semibold ${
                      isLiveCard
                        ? 'border-emerald-500/60 bg-emerald-500/20 text-emerald-200'
                        : 'border-sky-500/40 bg-slate-950/85 text-sky-300 hover:bg-sky-500/20'
                    }`}
                  >
                    <Eye className="h-3 w-3" />
                    {isLiveCard ? 'Stop Live' : 'Watch Live'}
                  </button>
                </div>
              </div>

              <div className="rounded-lg bg-slate-950 px-3 py-2 text-xs font-mono text-slate-300 truncate border border-slate-800">
                {humanizeRtspUrl(cam.source_url)}
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs text-slate-400">
                <div>
                  Stream: {cam.stream_mode || 'AUTO_BEST'} · Plate Cutoff: {(cam.plate_confidence_threshold * 100).toFixed(0)}%
                </div>
                <div>
                  {cam.windshield_enabled
                    ? `Windshield ROI: ON (Logo ${(cam.logo_confidence_threshold * 100).toFixed(0)}%)`
                    : 'Mode: Number Plate Focus (Windshield OFF)'}
                </div>
              </div>

              {live.last_checked_at && (
                <div className="text-[11px] text-slate-500">
                  Last 15-min audit: {formatDateTime(live.last_checked_at)}
                </div>
              )}

              {probe && (
                <div
                  className={`rounded-lg px-3 py-2 text-xs border ${
                    probe.reachable
                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
                      : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
                  }`}
                >
                  {probe.reachable
                    ? `Reachable: ${probe.width}x${probe.height} @ ${probe.fps} FPS`
                    : `Offline: ${probe.error}`}
                </div>
              )}

              <div className="pt-1 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={togglingId === cam.id}
                  onClick={() => handleToggle(cam.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                    cam.is_active
                      ? 'border-amber-500/40 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
                      : 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                  }`}
                >
                  {cam.is_active ? (
                    <>
                      <PauseCircle className="h-3.5 w-3.5" />
                      Stop Scanning
                    </>
                  ) : (
                    <>
                      <PlayCircle className="h-3.5 w-3.5" />
                      Start Scanning
                    </>
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => handleTest(cam.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs text-white"
                >
                  <Wifi className="h-3.5 w-3.5 text-sky-400" />
                  Test Stream
                </button>
                {cam.barrier_driver !== 'NONE' ? (
                  <button
                    type="button"
                    onClick={() => handleTestCardBarrier(cam, 'cycle')}
                    disabled={cardBarrierResults[cam.id]?.testing}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 hover:bg-emerald-500/20 px-3 py-1.5 text-xs text-emerald-200 disabled:opacity-60"
                    title="Test per-camera Boom Barrier (sends OPEN -> CLOSE cycle and verifies HTTP/USB response)"
                  >
                    <DoorOpen className="h-3.5 w-3.5" />
                    {cardBarrierResults[cam.id]?.testing ? 'Testing...' : 'Test Barrier (Open/Close)'}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => openEdit(cam)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/70 hover:bg-slate-800 px-2.5 py-1.5 text-[11px] text-slate-300"
                    title="Barrier API disabled for this camera — ANPR tracking still logs to Dashboard. Click to enable barrier."
                  >
                    ANPR Only (No Barrier)
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => openRoiEditor(cam)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 px-3 py-1.5 text-xs text-emerald-300"
                >
                  <Crop className="h-3.5 w-3.5" />
                  Edit ROIs
                </button>
                <button
                  type="button"
                  onClick={() => openEdit(cam)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
                >
                  <Edit2 className="h-3.5 w-3.5" />
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(cam.id)}
                  className="ml-auto inline-flex items-center gap-1 rounded-lg border border-rose-500/30 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-500/15"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
              {cardBarrierResults[cam.id] && (
                <div
                  className={`rounded-lg px-3 py-2 text-xs border ${
                    cardBarrierResults[cam.id].testing
                      ? 'border-slate-700 bg-slate-950 text-slate-300'
                      : cardBarrierResults[cam.id].accepted
                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
                      : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
                  }`}
                >
                  {cardBarrierResults[cam.id].testing
                    ? 'Testing Boom Barrier API...'
                    : cardBarrierResults[cam.id].accepted
                    ? `BARRIER OK: ${(cardBarrierResults[cam.id].driver_results || [])
                        .map((r) => `${r.driver}: ${r.detail} (${r.duration_ms}ms)`)
                        .join(' | ')}`
                    : `BARRIER ERROR: ${cardBarrierResults[cam.id].error || 'Failed to open'}`}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Create/Edit Camera Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-bold text-white">
                {editingId ? 'Edit Camera & Gate' : 'Add Camera & Gate'}
              </h3>
              <button type="button" onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            {error && (
              <div className="mb-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                {error}
              </div>
            )}
            <form onSubmit={handleSave} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Camera Name</label>
                  <input
                    type="text"
                    required
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">
                    Shared Gate / Barrier Name
                  </label>
                  <input
                    type="text"
                    required
                    value={form.gate_name}
                    onChange={(e) => setForm({ ...form, gate_name: e.target.value })}
                    placeholder="Use same name for 2 cams on 1 barrier"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Camera Type (Entry / Exit)</label>
                  <select
                    value={form.camera_type}
                    onChange={(e) => setForm({ ...form, camera_type: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="ENTRY">ENTRY (Check-In)</option>
                    <option value="EXIT">EXIT (Check-Out)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Speed Optimization</label>
                  <select
                    value={form.speed_profile}
                    onChange={(e) => setForm({ ...form, speed_profile: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="HIGH_SPEED_25KMH">20-25 km/h Fast Gate Scan (Recommended)</option>
                    <option value="STANDARD">Standard Speed</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Resolution / Channel Mode</label>
                  <select
                    value={form.stream_mode || 'AUTO_BEST'}
                    onChange={(e) => setForm({ ...form, stream_mode: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="AUTO_BEST">Auto Best (HD + Sub Fallback)</option>
                    <option value="MAIN_STREAM">Main Stream (Sharpest Day/Night)</option>
                    <option value="SUB_STREAM">Sub-Stream (Low Bandwidth)</option>
                  </select>
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-950 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-emerald-300">
                    Camera Stream Preview (Starts only when clicked — Zero RAM Waste)
                  </span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => runAutoDiscover(true)}
                      disabled={discovering}
                      className="rounded border border-sky-500/40 bg-sky-500/15 px-2 py-1 text-[11px] text-sky-200"
                    >
                      {discovering ? 'Scanning...' : 'Auto-Scan Hardware'}
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const res = await api.post('/api/cameras/test-url', {
                            source_url: form.source_url,
                          });
                          setModalProbe(res.data);
                          if (res.data?.reachable) setModalPreviewLive(true);
                        } catch {
                          setModalProbe({ reachable: false, error: 'Failed to test URL' });
                        }
                      }}
                      className="rounded border border-emerald-500/40 bg-emerald-500/15 px-2 py-1 text-[11px] text-emerald-200"
                    >
                      Check Active Status
                    </button>
                    <button
                      type="button"
                      onClick={() => setModalPreviewLive((v) => !v)}
                      className="rounded border border-slate-600 bg-slate-900 px-2 py-1 text-[11px] text-slate-200"
                    >
                      {modalPreviewLive ? 'Hide Video' : 'Show Live Video'}
                    </button>
                  </div>
                </div>
                {discovery && (discovery.lan_cameras?.length > 0 || discovery.webcams?.length > 0) && (
                  <div className="flex flex-wrap gap-1.5">
                    {discovery.lan_cameras.map((c, idx) => (
                      <button
                        key={`lan-${idx}`}
                        type="button"
                        onClick={() => setForm({ ...form, source_url: c.suggested_rtsp_url })}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-sky-300 hover:border-sky-400"
                      >
                        Use {c.label}
                      </button>
                    ))}
                    {discovery.webcams.map((w, idx) => (
                      <button
                        key={`cam-${idx}`}
                        type="button"
                        onClick={() => setForm({ ...form, source_url: w.source_url })}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-emerald-300 hover:border-emerald-400"
                      >
                        Use {w.label}
                      </button>
                    ))}
                  </div>
                )}
                {modalProbe && (
                  <div
                    className={`text-[11px] px-2.5 py-1.5 rounded ${
                      modalProbe.reachable
                        ? 'bg-emerald-500/15 text-emerald-200'
                        : 'bg-rose-500/15 text-rose-200'
                    }`}
                  >
                    {modalProbe.reachable
                      ? `ACTIVE: ${modalProbe.width}x${modalProbe.height} @ ${modalProbe.fps} FPS`
                      : `OFFLINE / ISSUE: ${modalProbe.error}`}
                  </div>
                )}
                {modalPreviewLive && form.source_url && (
                  <div className="aspect-video bg-black rounded-lg overflow-hidden border border-slate-800 flex items-center justify-center">
                    <SmoothCameraFeed
                      src={buildMediaUrl(
                        `/api/cameras/preview-snapshot?source_url=${encodeURIComponent(form.source_url)}`
                      )}
                      live
                      intervalMs={260}
                      alt="Live Preview"
                      fallbackLabel="Waiting for stream — verify IP, Password & Channel"
                    />
                  </div>
                )}
                <p className="text-[10px] text-slate-400">
                  20-25 km/h Tip: Set camera shutter to 1/1000s and 25+ FPS for razor-sharp plate capture.
                </p>
              </div>

              <div className="rounded-xl border border-sky-500/30 bg-sky-950/20 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <span className="text-xs font-semibold text-sky-200">
                    Auto-Saved Camera / NVR Credentials (Auto-builds RTSP URL syntax live)
                  </span>
                  <span className="text-[10px] text-emerald-300">
                    Type normal password (even with @) — handled internally in backend without showing %40
                  </span>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <select
                    value={nvrBrand}
                    onChange={(e) => updateNvrField({ brand: e.target.value })}
                    className="col-span-2 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white"
                  >
                    <option value="cpplus_sub">CP Plus / Dahua (Sub-Stream · Low RAM)</option>
                    <option value="cpplus_main">CP Plus / Dahua (Main Stream · HD)</option>
                    <option value="hik_sub">Hikvision NVR (Sub-Stream · Low RAM)</option>
                    <option value="hik_main">Hikvision NVR (Main Stream · HD)</option>
                  </select>
                  <input
                    type="text"
                    value={nvrIp}
                    onChange={(e) => updateNvrField({ ip: e.target.value })}
                    placeholder="Camera / NVR IP (192.168.1.220)"
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs font-mono text-white"
                  />
                  <input
                    type="number"
                    min={1}
                    max={64}
                    value={nvrChannel}
                    onChange={(e) => updateNvrField({ channel: Number(e.target.value) || 1 })}
                    placeholder="Ch #"
                    title="Camera / NVR Channel Number"
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={nvrUser}
                    onChange={(e) => updateNvrField({ user: e.target.value })}
                    placeholder="Camera / NVR Username (admin)"
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                  />
                  <input
                    type="password"
                    value={nvrPass}
                    onChange={(e) => updateNvrField({ pass: e.target.value })}
                    placeholder="Camera / NVR Password (auto-remembered)"
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs text-slate-300 mb-1">
                  Auto-Generated Source URL (Editable for custom RTSP / webcam://0 / file://...)
                </label>
                <input
                  type="text"
                  required
                  value={form.source_url}
                  onChange={(e) => {
                    const val = e.target.value;
                    setForm({ ...form, source_url: val });
                    const p = parseRtspSourceUrl(val);
                    if (p) {
                      setNvrIp(p.ip);
                      setNvrUser(p.user);
                      setNvrPass(p.pass);
                      setNvrChannel(p.channel);
                      setNvrBrand(p.brand);
                    }
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                />
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 space-y-1.5">
                <label className="block text-xs text-slate-300">
                  Reverse-Log Sensor URL (Optional — Polls IR Remote / Boom Limit Switch)
                </label>
                <input
                  type="text"
                  value={reverseSensorUrl}
                  onChange={(e) => setReverseSensorUrl(e.target.value)}
                  placeholder="http://192.168.1.241:1880/barrier/state (returns 1 or true when open)"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-mono text-white"
                />
                {editingId && (
                  <p className="text-[10px] text-sky-300 font-mono">
                    Or push from Barrier / IP Cam Alarm-In: POST /api/barrier/{editingId}/reverse-trigger
                  </p>
                )}
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Plate Threshold</label>
                  <input
                    type="number"
                    step="0.05"
                    min="0.1"
                    max="1.0"
                    value={form.plate_confidence_threshold}
                    onChange={(e) => setForm({ ...form, plate_confidence_threshold: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Logo Threshold</label>
                  <input
                    type="number"
                    step="0.05"
                    min="0.1"
                    max="1.0"
                    value={form.logo_confidence_threshold}
                    onChange={(e) => setForm({ ...form, logo_confidence_threshold: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Cooldown (s)</label>
                  <input
                    type="number"
                    min="1"
                    max="300"
                    value={form.cooldown_seconds}
                    onChange={(e) => setForm({ ...form, cooldown_seconds: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2.5 flex items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.windshield_enabled)}
                    onChange={(e) => setForm({ ...form, windshield_enabled: e.target.checked })}
                  />
                  <span>
                    Enable Windshield ROI &amp; Logo Tracking <span className="text-slate-400">(Optional — keep OFF for Number Plate focus)</span>
                  </span>
                </label>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="inline-flex items-center gap-2 text-xs font-semibold text-white cursor-pointer">
                    <input
                      type="checkbox"
                      checked={form.barrier_driver !== 'NONE'}
                      onChange={(e) => {
                        const enabled = e.target.checked;
                        if (!enabled) {
                          setForm({ ...form, barrier_driver: 'NONE' });
                        } else {
                          if (!httpUsername && nvrUser) setHttpUsername(nvrUser);
                          if (!httpPassword && nvrPass) setHttpPassword(nvrPass);
                          setForm({ ...form, barrier_driver: 'HTTP_RELAY' });
                        }
                      }}
                    />
                    Enable Boom Barrier Trigger (Optional — Leave unchecked for Monitor-Only / Zero Clash)
                  </label>
                  <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={form.is_active}
                      onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
                    />
                    Camera Active (Auto AI Scan)
                  </label>
                </div>

                {form.barrier_driver === 'NONE' ? (
                  <p className="text-[11px] text-emerald-300">
                    Monitor Only Active: Camera reads plates and logs vehicles passively without sending barrier commands or clashing with existing NVR/vendor software.
                  </p>
                ) : (
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Barrier Driver</label>
                    <select
                      value={form.barrier_driver}
                      onChange={(e) => setForm({ ...form, barrier_driver: e.target.value })}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    >
                      <option value="HTTP_RELAY">HTTP_RELAY (Camera AlarmOut / LAN Relay)</option>
                      <option value="USB_RELAY">USB_RELAY (1 or 2+ USB COMs)</option>
                      <option value="USB_AND_HTTP">USB_AND_HTTP (2+ USB &amp; 2+ HTTP)</option>
                      <option value="MOCK">MOCK (Simulation)</option>
                      <option value="NONE">NONE (Monitor Only)</option>
                    </select>
                  </div>
                )}
              </div>

              {form.barrier_driver !== 'MOCK' && form.barrier_driver !== 'NONE' && (
                <div>
                  <label className="block text-xs text-slate-300 mb-1">
                    Multi-Relay Condition
                  </label>
                  <select
                    value={relayPolicy}
                    onChange={(e) => setRelayPolicy(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                  >
                    <option value="ANY">Either / Or (ANY relay accepted opens gate)</option>
                    <option value="ALL">Strict ALL (Every configured relay must accept)</option>
                  </select>
                </div>
              )}

              {(form.barrier_driver === 'HTTP_RELAY' || form.barrier_driver === 'USB_AND_HTTP') && (
                <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-sky-300">
                      HTTP / Camera Built-In Relay Settings
                    </span>
                    <button
                      type="button"
                      onClick={applyCameraRelayPreset}
                      className="rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 px-2.5 py-1 text-[11px] font-semibold text-sky-200"
                    >
                      Auto-Fill CP Plus Camera Relay (from Source URL)
                    </button>
                  </div>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">
                      HTTP Open / Trigger URLs (1 per line or comma-separated)
                    </label>
                    <textarea
                      rows={2}
                      value={httpRelayUrls}
                      onChange={(e) => setHttpRelayUrls(e.target.value)}
                      placeholder="http://192.168.1.248/cpapi/configManager.cgi?action=setConfig&AlarmOut[0].Mode=1"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">
                      HTTP Close / Reset URLs (optional — auto-sets Mode=2 for CP Plus if blank)
                    </label>
                    <textarea
                      rows={2}
                      value={httpCloseUrls}
                      onChange={(e) => setHttpCloseUrls(e.target.value)}
                      placeholder="http://192.168.1.248/cpapi/configManager.cgi?action=setConfig&AlarmOut[0].Mode=2"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block text-xs text-slate-300 mb-1">
                        Relay Auth Username (Digest/Basic)
                      </label>
                      <input
                        type="text"
                        value={httpUsername}
                        onChange={(e) => setHttpUsername(e.target.value)}
                        placeholder="admin (optional)"
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
                      />
                    </div>
                    <div>
                      <label className="block text-xs text-slate-300 mb-1">
                        Relay Auth Password
                      </label>
                      <input
                        type="password"
                        value={httpPassword}
                        onChange={(e) => setHttpPassword(e.target.value)}
                        placeholder="Camera password (optional)"
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
                      />
                    </div>
                  </div>
                </div>
              )}
              {(form.barrier_driver === 'USB_RELAY' || form.barrier_driver === 'USB_AND_HTTP') && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label className="block text-xs font-semibold text-slate-200">
                      USB Relay Serial Port (Auto-Detected from PC)
                    </label>
                    <button
                      type="button"
                      onClick={loadCameras}
                      className="rounded border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 text-[10px] font-semibold text-sky-200 hover:bg-sky-500/25"
                    >
                      Re-Scan USB Ports
                    </button>
                  </div>
                  {availablePorts.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {availablePorts.map((p) => {
                        const isSelected = parseTargets(usbPortsText).includes(p.device);
                        return (
                          <button
                            key={p.device}
                            type="button"
                            onClick={() => setUsbPortsText(p.device)}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-mono transition ${
                              isSelected
                                ? 'border-emerald-500 bg-emerald-500/20 text-emerald-200 font-bold'
                                : 'border-slate-700 bg-slate-900 text-sky-300 hover:border-sky-400'
                            }`}
                          >
                            Auto-Detected: {p.device} {p.description ? `(${p.description})` : ''}
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
                      No USB Relay cable detected on this PC. Plug in USB relay &amp; click Re-Scan, or use Network API / Monitor Only.
                    </div>
                  )}
                  <input
                    type="text"
                    value={usbPortsText}
                    onChange={(e) => setUsbPortsText(e.target.value)}
                    placeholder={availablePorts?.[0]?.device ? `Selected: ${availablePorts[0].device}` : 'Optional manual COM port (e.g. COM4)'}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                  />
                </div>
              )}

              {/* 1-Click Test Boom Barrier Connection (Shows Status Code / COM / Error Directly) */}
              {form.barrier_driver !== 'NONE' && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-200">
                      Test Boom Barrier API / Relay (No CMD Required)
                    </span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={testingBarrier}
                        onClick={() => handleTestBarrierModal('open')}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-500/40 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 disabled:opacity-50"
                      >
                        <DoorOpen className="h-3.5 w-3.5" />
                        {testingBarrier ? 'Testing...' : 'Test Open'}
                      </button>
                      <button
                        type="button"
                        disabled={testingBarrier}
                        onClick={() => handleTestBarrierModal('close')}
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 px-2.5 py-1 text-[11px] font-semibold text-slate-200 disabled:opacity-50"
                      >
                        <DoorClosed className="h-3.5 w-3.5" />
                        Test Close
                      </button>
                    </div>
                  </div>
                  {modalBarrierTest && (
                    <div
                      className={`rounded-lg px-3 py-2 text-xs border space-y-1 ${
                        modalBarrierTest.accepted
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
                          : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
                      }`}
                    >
                      <div className="font-bold">
                        {modalBarrierTest.accepted
                          ? `SUCCESS (${modalBarrierTest.action}): Barrier Relay Responded!`
                          : `FAILED (${modalBarrierTest.action}): ${modalBarrierTest.error || 'No relay accepted'}`}
                      </div>
                      {(modalBarrierTest.driver_results || []).map((r, i) => (
                        <div key={i} className="font-mono text-[11px] opacity-90 break-all">
                          [{r.driver}] {r.target} → {r.accepted ? 'ACCEPTED' : 'FAILED'}: {r.detail} ({r.duration_ms}ms)
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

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
                  Save Camera
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Interactive Visual ROI Editor Modal */}
      {roiCam && (
        <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4">
          <div className="w-full max-w-3xl rounded-2xl border border-slate-700 bg-slate-900 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-base font-bold text-white">Visual ROI Editor — {roiCam.name}</h3>
                <p className="text-xs text-slate-400">
                  Select a zone below and click-drag on the camera snapshot to set the detection box
                </p>
              </div>
              <button type="button" onClick={() => setRoiCam(null)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setActiveRoiTarget('plate')}
                  className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                    activeRoiTarget === 'plate'
                      ? 'border-emerald-400 bg-emerald-500/20 text-emerald-300'
                      : 'border-slate-700 bg-slate-950 text-slate-400'
                  }`}
                >
                  Draw License Plate ROI (Main Focus)
                </button>
                {windshieldEnabledRoi && (
                  <button
                    type="button"
                    onClick={() => setActiveRoiTarget('windshield')}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                      activeRoiTarget === 'windshield'
                        ? 'border-amber-400 bg-amber-500/20 text-amber-300'
                        : 'border-slate-700 bg-slate-950 text-slate-400'
                    }`}
                  >
                    Draw Windshield ROI (Optional)
                  </button>
                )}
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={windshieldEnabledRoi}
                  onChange={(e) => {
                    const next = e.target.checked;
                    setWindshieldEnabledRoi(next);
                    if (!next) setActiveRoiTarget('plate');
                  }}
                />
                Enable Windshield ROI &amp; Tracking (Off by default)
              </label>
            </div>

            <div
              ref={roiStageRef}
              onMouseDown={onMouseDownStage}
              onMouseUp={onMouseUpStage}
              className="relative aspect-video bg-slate-950 rounded-xl overflow-hidden border border-slate-700 cursor-crosshair select-none"
            >
              <img
                src={buildMediaUrl(`/api/cameras/${roiCam.id}/snapshot?live=1`)}
                alt="ROI calibration snapshot"
                draggable={false}
                className="w-full h-full object-fill pointer-events-none"
              />
              <div
                style={{
                  left: `${plateRoi.x * 100}%`,
                  top: `${plateRoi.y * 100}%`,
                  width: `${plateRoi.w * 100}%`,
                  height: `${plateRoi.h * 100}%`,
                }}
                className="absolute border-2 border-emerald-400 bg-emerald-500/15 pointer-events-none"
              >
                <span className="bg-emerald-500 text-slate-950 text-[10px] font-bold px-1.5 py-0.5">
                  PLATE ROI
                </span>
              </div>
              {windshieldEnabledRoi && (
                <div
                  style={{
                    left: `${windRoi.x * 100}%`,
                    top: `${windRoi.y * 100}%`,
                    width: `${windRoi.w * 100}%`,
                    height: `${windRoi.h * 100}%`,
                  }}
                  className="absolute border-2 border-amber-400 bg-amber-500/15 pointer-events-none"
                >
                  <span className="bg-amber-400 text-slate-950 text-[10px] font-bold px-1.5 py-0.5">
                    WINDSHIELD ROI (OPTIONAL)
                  </span>
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRoiCam(null)}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={saveRoi}
                className="rounded-lg bg-emerald-500 hover:bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950"
              >
                Save ROIs
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
