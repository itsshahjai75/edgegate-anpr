import 'package:flutter/material.dart';
import '../models/anpr_models.dart';
import '../services/api_service.dart';

class CamerasScreen extends StatefulWidget {
  final ApiService api;
  final int syncRevision;

  const CamerasScreen({super.key, required this.api, this.syncRevision = 0});

  @override
  State<CamerasScreen> createState() => _CamerasScreenState();
}

class _CamerasScreenState extends State<CamerasScreen> {
  List<CameraModel> _cameras = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant CamerasScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.syncRevision != widget.syncRevision) {
      _load();
    }
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final list = await widget.api.listCameras();
      if (mounted) setState(() => _cameras = list);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _showCameraDialog([CameraModel? existing]) async {
    final nameCtrl = TextEditingController(text: existing?.name ?? '');
    final gateCtrl = TextEditingController(text: existing?.gateName ?? 'Main Gate');
    final urlCtrl = TextEditingController(
      text: existing?.sourceUrl ?? 'rtsp://admin:password@192.168.1.200:554/cam/realmonitor?channel=1&subtype=1',
    );
    final cdCtrl = TextEditingController(text: '${existing?.cooldownSeconds ?? 5}');
    String driver = existing?.barrierDriver ?? 'NONE';
    const drivers = ['NONE', 'MOCK', 'USB_AND_HTTP', 'HTTP_RELAY', 'USB_RELAY'];
    if (!drivers.contains(driver)) driver = 'NONE';

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(existing == null ? 'Add Camera & Gate' : 'Edit Camera'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Camera Name')),
              const SizedBox(height: 8),
              TextField(controller: gateCtrl, decoration: const InputDecoration(labelText: 'Gate Name')),
              const SizedBox(height: 8),
              TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Source URI (rtsp://, webcam://0, file://...)')),
              const SizedBox(height: 8),
              TextField(
                controller: cdCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'Cooldown (seconds)'),
              ),
              const SizedBox(height: 8),
              DropdownButtonFormField<String>(
                initialValue: driver,
                decoration: const InputDecoration(labelText: 'Barrier Driver'),
                items: const ['NONE', 'MOCK', 'USB_AND_HTTP', 'HTTP_RELAY', 'USB_RELAY']
                    .map((d) => DropdownMenuItem(value: d, child: Text(d == 'NONE' ? 'NONE (Monitor Only)' : d)))
                    .toList(),
                onChanged: (v) {
                  if (v != null) driver = v;
                },
              ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              final payload = {
                'name': nameCtrl.text.trim(),
                'gate_name': gateCtrl.text.trim(),
                'source_url': urlCtrl.text.trim(),
                'cooldown_seconds': int.tryParse(cdCtrl.text) ?? 10,
                'barrier_driver': driver,
              };
              if (existing == null) {
                await widget.api.createCamera(payload);
              } else {
                await widget.api.updateCamera(existing.id, payload);
              }
              if (ctx.mounted) Navigator.pop(ctx, true);
            },
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (ok == true) _load();
  }

  Future<void> _showRoiDialog(CameraModel cam) async {
    double px = cam.plateRoi.x;
    double py = cam.plateRoi.y;
    double pw = cam.plateRoi.w;
    double ph = cam.plateRoi.h;

    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Adjust Plate ROI — ${cam.name}'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('X: ${px.toStringAsFixed(2)}  Y: ${py.toStringAsFixed(2)}'),
              Slider(value: px, onChanged: (v) => setLocal(() => px = v)),
              Slider(value: py, onChanged: (v) => setLocal(() => py = v)),
              Text('W: ${pw.toStringAsFixed(2)}  H: ${ph.toStringAsFixed(2)}'),
              Slider(value: pw, min: 0.1, max: 1.0, onChanged: (v) => setLocal(() => pw = v)),
              Slider(value: ph, min: 0.1, max: 1.0, onChanged: (v) => setLocal(() => ph = v)),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                await widget.api.updateCameraRoi(
                  cam.id,
                  plateRoi: RoiBoxModel(x: px, y: py, w: pw, h: ph),
                  windshieldRoi: cam.windshieldRoi,
                );
                if (ctx.mounted) Navigator.pop(ctx, true);
              },
              child: const Text('Save ROI'),
            ),
          ],
        ),
      ),
    );
    if (saved == true) _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _showCameraDialog(),
        icon: const Icon(Icons.add_a_photo),
        label: const Text('Add Camera'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView.builder(
                padding: const EdgeInsets.fromLTRB(12, 12, 12, 84),
                itemCount: _cameras.length,
                itemBuilder: (ctx, i) {
                  final cam = _cameras[i];
                  return Card(
                    margin: const EdgeInsets.only(bottom: 10),
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  cam.name,
                                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                                ),
                              ),
                              Chip(label: Text(cam.barrierDriver)),
                            ],
                          ),
                          Text('${cam.gateName} · Cooldown ${cam.cooldownSeconds}s',
                              style: const TextStyle(fontSize: 12, color: Colors.white60)),
                          const SizedBox(height: 6),
                          Text(cam.sourceUrl,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontSize: 11, fontFamily: 'monospace')),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 8,
                            runSpacing: 4,
                            children: [
                              OutlinedButton.icon(
                                onPressed: () async {
                                  await widget.api.toggleCamera(cam.id);
                                  _load();
                                },
                                icon: Icon(
                                  cam.isActive ? Icons.pause_circle_outline : Icons.play_circle_outline,
                                  size: 16,
                                ),
                                label: Text(cam.isActive ? 'Pause' : 'Enable'),
                              ),
                              OutlinedButton.icon(
                                onPressed: () async {
                                  final messenger = ScaffoldMessenger.of(context);
                                  final res = await widget.api.testCamera(cam.id);
                                  if (!mounted) return;
                                  messenger.showSnackBar(
                                    SnackBar(
                                      content: Text(
                                        res['reachable'] == true
                                            ? 'Online: ${res['width']}x${res['height']}'
                                            : 'Offline: ${res['error']}',
                                      ),
                                    ),
                                  );
                                },
                                icon: const Icon(Icons.wifi_tethering, size: 16),
                                label: const Text('Test'),
                              ),
                              OutlinedButton.icon(
                                onPressed: () => _showRoiDialog(cam),
                                icon: const Icon(Icons.crop, size: 16),
                                label: const Text('ROI'),
                              ),
                              IconButton(
                                icon: const Icon(Icons.edit),
                                onPressed: () => _showCameraDialog(cam),
                              ),
                              IconButton(
                                icon: const Icon(Icons.delete_outline, color: Colors.redAccent),
                                onPressed: () async {
                                  await widget.api.deleteCamera(cam.id);
                                  _load();
                                },
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  );
                },
              ),
            ),
    );
  }
}
