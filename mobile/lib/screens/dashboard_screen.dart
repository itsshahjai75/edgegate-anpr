import 'package:flutter/material.dart';
import '../models/anpr_models.dart';
import '../services/api_service.dart';
import '../widgets/proxied_mjpeg_view.dart';

class DashboardScreen extends StatefulWidget {
  final ApiService api;
  final Map<int, String> barrierStatuses;
  final List<ScanEventModel> liveScans;
  final int syncRevision;

  const DashboardScreen({
    super.key,
    required this.api,
    required this.barrierStatuses,
    required this.liveScans,
    this.syncRevision = 0,
  });

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  List<CameraModel> _cameras = [];
  List<ScanEventModel> _initialScans = [];
  bool _loading = true;
  bool _overlay = true;

  @override
  void initState() {
    super.initState();
    _loadData();
  }

  @override
  void didUpdateWidget(covariant DashboardScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.syncRevision != widget.syncRevision) {
      _loadData();
    }
  }

  Future<void> _loadData() async {
    setState(() => _loading = true);
    try {
      final cams = await widget.api.listCameras();
      final scans = await widget.api.listScans(limit: 25);
      if (!mounted) return;
      setState(() {
        _cameras = cams;
        _initialScans = scans;
      });
    } catch (_) {
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _manualBarrier(int camId, String action) async {
    try {
      await widget.api.triggerBarrier(camId, action);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Barrier $action command sent')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Override failed: $e')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final mergedScans = <ScanEventModel>[
      ...widget.liveScans,
      ..._initialScans.where(
        (s) => !widget.liveScans.any((live) => live.id != null && live.id == s.id),
      ),
    ];

    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }

    return RefreshIndicator(
      onRefresh: _loadData,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Live Gate Feeds',
                style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
              ),
              FilterChip(
                label: const Text('ROI Overlay'),
                selected: _overlay,
                onSelected: (v) => setState(() => _overlay = v),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (_cameras.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(20),
                child: Text('No cameras configured. Add one in the Cameras tab.'),
              ),
            )
          else
            ..._cameras.map((cam) {
              final barrierState = widget.barrierStatuses[cam.id] ?? 'CLOSED';
              final isOpen = barrierState == 'OPEN' || barrierState == 'OPENING';
              return Card(
                margin: const EdgeInsets.only(bottom: 14),
                clipBehavior: Clip.antiAlias,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    ListTile(
                      dense: true,
                      title: Text(cam.name, style: const TextStyle(fontWeight: FontWeight.bold)),
                      subtitle: Text('${cam.gateName} · ${cam.barrierDriver}'),
                      trailing: Chip(
                        label: Text(
                          barrierState,
                          style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold),
                        ),
                        backgroundColor: isOpen
                            ? const Color(0xFF10B981).withAlpha(45)
                            : Colors.blueGrey.withAlpha(55),
                      ),
                    ),
                    AspectRatio(
                      aspectRatio: 16 / 9,
                      child: Container(
                        color: Colors.black,
                        child: ProxiedMjpegView(
                          streamUrl: widget.api.buildMediaUrl(
                            '/api/cameras/${cam.id}/stream?overlay=$_overlay',
                          ),
                          snapshotUrl: widget.api.buildMediaUrl(
                            '/api/cameras/${cam.id}/snapshot?overlay=$_overlay',
                          ),
                        ),
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.all(12),
                      child: Row(
                        children: [
                          Expanded(
                            child: FilledButton.icon(
                              onPressed: () => _manualBarrier(cam.id, 'open'),
                              icon: const Icon(Icons.lock_open, size: 18),
                              label: const Text('Manual Open'),
                            ),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () => _manualBarrier(cam.id, 'close'),
                              icon: const Icon(Icons.lock, size: 18),
                              label: const Text('Close'),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              );
            }),
          const SizedBox(height: 8),
          const Text(
            'Recent Scans & Alarms',
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          if (mergedScans.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(16),
                child: Text('No gate scan events logged yet.'),
              ),
            )
          else
            ...mergedScans.take(25).map((scan) {
              final denied = scan.scanStatus == 'DENIED';
              return Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  leading: scan.snapshotUrl != null
                      ? ClipRRect(
                          borderRadius: BorderRadius.circular(8),
                          child: Image.network(
                            widget.api.buildMediaUrl(scan.snapshotUrl!),
                            width: 56,
                            height: 44,
                            fit: BoxFit.cover,
                            errorBuilder: (_, __, ___) => const Icon(Icons.image_not_supported),
                          ),
                        )
                      : Icon(
                          denied ? Icons.warning_amber_rounded : Icons.check_circle,
                          color: denied ? Colors.redAccent : const Color(0xFF10B981),
                        ),
                  title: Text(
                    scan.detectedText ?? scan.matchedCompany ?? 'Unrecognized',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  subtitle: Text(
                    '${scan.cameraName} · ${scan.scanStatus} (${(scan.confidence * 100).round()}%)',
                    style: const TextStyle(fontSize: 12),
                  ),
                  trailing: Text(
                    scan.barrierAction,
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.bold,
                      color: denied ? Colors.redAccent : const Color(0xFF10B981),
                    ),
                  ),
                ),
              );
            }),
        ],
      ),
    );
  }
}
