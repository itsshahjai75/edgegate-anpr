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
  final Map<int, bool> _liveCams = {};
  String _scanFilter = 'all'; // all | pending | verified | unverified
  bool _loading = true;
  bool _overlay = true;
  int? _busyScanId;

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
      final scans = await widget.api.listScans(limit: 50);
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
    final messenger = ScaffoldMessenger.of(context);
    try {
      await widget.api.triggerBarrier(camId, action);
      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(content: Text('Barrier ${action.toUpperCase()} command sent')),
      );
    } catch (e) {
      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(content: Text('Barrier command failed: $e')),
      );
    }
  }

  Future<void> _guardDecision(int scanId, bool approve) async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busyScanId = scanId);
    try {
      final updated = approve
          ? await widget.api.confirmScan(scanId)
          : await widget.api.rejectScan(scanId);
      if (!mounted) return;
      setState(() {
        _initialScans = _initialScans.map((s) => s.id == scanId ? updated : s).toList();
      });
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            approve
                ? 'Approved & opened gate for ${updated.detectedText ?? "#$scanId"}'
                : 'Rejected entry for ${updated.detectedText ?? "#$scanId"}',
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      messenger.showSnackBar(SnackBar(content: Text('Action failed: $e')));
    } finally {
      if (mounted) setState(() => _busyScanId = null);
    }
  }

  void _openReportShareSheet() {
    String range = 'today'; // today | week | all
    String status = ''; // '' | verified | unverified
    bool busy = false;
    Map<String, dynamic>? summary;

    String? dateFromFor(String r) {
      final now = DateTime.now();
      if (r == 'today') {
        return '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')}';
      }
      if (r == 'week') {
        final d = now.subtract(const Duration(days: 7));
        return '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
      }
      return null;
    }

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheet) {
          Future<void> refreshPreview() async {
            setSheet(() => busy = true);
            try {
              final data = await widget.api.getAnalysisReport(
                status: status.isEmpty ? null : status,
                dateFrom: dateFromFor(range),
                limit: 100,
              );
              setSheet(() => summary = data['summary'] as Map<String, dynamic>?);
            } catch (_) {
            } finally {
              setSheet(() => busy = false);
            }
          }

          Future<void> exportAndHandle(String mode) async {
            final messenger = ScaffoldMessenger.of(context);
            setSheet(() => busy = true);
            try {
              final df = dateFromFor(range);
              final st = status.isEmpty ? null : status;
              if (mode == 'summary_wa') {
                final data = await widget.api.getAnalysisReport(
                  status: st,
                  dateFrom: df,
                  limit: 20,
                );
                final s = (data['summary'] as Map<String, dynamic>?) ?? {};
                final items = (data['items'] as List<dynamic>?) ?? [];
                final buf = StringBuffer()
                  ..writeln('*EdgeGate ANPR Gate Report*')
                  ..writeln('Range: ${range.toUpperCase()} | Generated: ${formatEdgeDateTime(DateTime.now().toIso8601String())}')
                  ..writeln('Total: ${s['total'] ?? 0} | Verified: ${s['verified'] ?? 0} | Unverified: ${s['unverified'] ?? 0}')
                  ..writeln('');
                for (final raw in items.take(10)) {
                  final m = raw as Map<String, dynamic>;
                  buf.writeln(
                    '• ${m['detected_text'] ?? 'UNREAD'} | ${m['scan_status']} | ${m['camera_name']} | ${formatEdgeDateTime(m['timestamp']?.toString())}',
                  );
                }
                await widget.api.shareReportText(buf.toString(), whatsappOnly: true);
                return;
              }

              final isPdf = mode.contains('pdf');
              final kind = isPdf ? 'pdf' : 'excel';
              final ext = isPdf ? 'pdf' : 'xlsx';
              final mime = isPdf
                  ? 'application/pdf'
                  : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
              final stamp = DateTime.now().toIso8601String().slice(0, 10);
              final fname = 'EdgeGate_Gate_Report_$stamp.$ext';
              final bytes = await widget.api.downloadReportBytes(
                kind,
                status: st,
                dateFrom: df,
              );

              if (mode.startsWith('save_')) {
                final loc = await widget.api.saveReportToDownloads(fname, mime, bytes);
                if (ctx.mounted) Navigator.pop(ctx);
                messenger.showSnackBar(
                  SnackBar(content: Text('Saved report to $loc')),
                );
              } else {
                final wa = mode.endsWith('_wa');
                await widget.api.shareReportFile(
                  fname,
                  mime,
                  bytes,
                  text: 'EdgeGate ANPR Gate Report ($range)',
                  whatsappOnly: wa,
                );
              }
            } catch (e) {
              messenger.showSnackBar(SnackBar(content: Text('Report error: $e')));
            } finally {
              if (ctx.mounted) setSheet(() => busy = false);
            }
          }

          if (summary == null && !busy) {
            Future.microtask(refreshPreview);
          }

          return Padding(
            padding: const EdgeInsets.fromLTRB(18, 18, 18, 28),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text(
                  'Download & Share Gate Report',
                  style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 6),
                const Text(
                  'Download PDF/Excel or send directly via WhatsApp / Share from anywhere.',
                  style: TextStyle(fontSize: 12, color: Colors.white60),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  children: [
                    ChoiceChip(
                      label: const Text('Today'),
                      selected: range == 'today',
                      onSelected: (_) {
                        setSheet(() => range = 'today');
                        refreshPreview();
                      },
                    ),
                    ChoiceChip(
                      label: const Text('Last 7 Days'),
                      selected: range == 'week',
                      onSelected: (_) {
                        setSheet(() => range = 'week');
                        refreshPreview();
                      },
                    ),
                    ChoiceChip(
                      label: const Text('All'),
                      selected: range == 'all',
                      onSelected: (_) {
                        setSheet(() => range = 'all');
                        refreshPreview();
                      },
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  children: [
                    ChoiceChip(
                      label: const Text('All Scans'),
                      selected: status == '',
                      onSelected: (_) {
                        setSheet(() => status = '');
                        refreshPreview();
                      },
                    ),
                    ChoiceChip(
                      label: const Text('Verified'),
                      selected: status == 'verified',
                      onSelected: (_) {
                        setSheet(() => status = 'verified');
                        refreshPreview();
                      },
                    ),
                    ChoiceChip(
                      label: const Text('Unverified'),
                      selected: status == 'unverified',
                      onSelected: (_) {
                        setSheet(() => status = 'unverified');
                        refreshPreview();
                      },
                    ),
                  ],
                ),
                if (summary != null) ...[
                  const SizedBox(height: 10),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(10),
                      child: Text(
                        'Records: ${summary!['total'] ?? 0}  ·  Verified: ${summary!['verified'] ?? 0}  ·  Unverified: ${summary!['unverified'] ?? 0}',
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold),
                        textAlign: TextAlign.center,
                      ),
                    ),
                  ),
                ],
                const SizedBox(height: 12),
                if (busy) const LinearProgressIndicator(),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: busy ? null : () => exportAndHandle('save_pdf'),
                        icon: const Icon(Icons.picture_as_pdf),
                        label: const Text('Save PDF'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: busy ? null : () => exportAndHandle('save_excel'),
                        icon: const Icon(Icons.table_chart),
                        label: const Text('Save Excel'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: FilledButton.icon(
                        onPressed: busy ? null : () => exportAndHandle('share_pdf_wa'),
                        icon: const Icon(Icons.share),
                        label: const Text('WhatsApp PDF'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: FilledButton.tonalIcon(
                        onPressed: busy ? null : () => exportAndHandle('summary_wa'),
                        icon: const Icon(Icons.chat),
                        label: const Text('WhatsApp Summary'),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final mergedScans = <ScanEventModel>[
      ...widget.liveScans,
      ..._initialScans.where(
        (s) => !widget.liveScans.any((live) => live.id != null && live.id == s.id),
      ),
    ];

    final filteredScans = mergedScans.where((s) {
      if (_scanFilter == 'pending') return s.scanStatus == 'PENDING_GUARD_CONFIRM';
      if (_scanFilter == 'verified') return s.isVerified;
      if (_scanFilter == 'unverified') return !s.isVerified;
      return true;
    }).toList();

    final pendingCount = mergedScans.where((s) => s.scanStatus == 'PENDING_GUARD_CONFIRM').length;

    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }

    return RefreshIndicator(
      onRefresh: _loadData,
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Live Gate Monitor',
                  style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
                ),
              ),
              IconButton(
                tooltip: 'Download / Share Report',
                onPressed: _openReportShareSheet,
                icon: const Icon(Icons.share, color: Color(0xFF10B981)),
              ),
              FilterChip(
                label: const Text('ROI'),
                selected: _overlay,
                onSelected: (v) => setState(() => _overlay = v),
              ),
            ],
          ),
          const SizedBox(height: 8),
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
              final noBarrier = cam.barrierDriver.toUpperCase() == 'NONE';
              final isLive = _liveCams[cam.id] == true;
              return Card(
                margin: const EdgeInsets.only(bottom: 12),
                clipBehavior: Clip.antiAlias,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    ListTile(
                      dense: true,
                      title: Text(cam.name, style: const TextStyle(fontWeight: FontWeight.bold)),
                      subtitle: Text('${cam.gateName} · ${cam.isActive ? "SCAN ON" : "PAUSED"}'),
                      trailing: Wrap(
                        spacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          TextButton.icon(
                            onPressed: () => setState(() => _liveCams[cam.id] = !isLive),
                            icon: Icon(isLive ? Icons.stop_circle_outlined : Icons.play_circle_outline, size: 16),
                            label: Text(isLive ? 'Stop' : 'Live', style: const TextStyle(fontSize: 11)),
                          ),
                          Chip(
                            label: Text(
                              noBarrier ? 'MONITOR ONLY' : barrierState,
                              style: const TextStyle(fontSize: 10, fontWeight: FontWeight.bold),
                            ),
                            backgroundColor: isOpen
                                ? const Color(0xFF10B981).withAlpha(45)
                                : Colors.blueGrey.withAlpha(55),
                          ),
                        ],
                      ),
                    ),
                    SizedBox(
                      height: 175,
                      width: double.infinity,
                      child: Container(
                        color: Colors.black,
                        child: isLive
                            ? ProxiedMjpegView(
                                streamUrl: widget.api.buildMediaUrl(
                                  '/api/cameras/${cam.id}/stream?overlay=$_overlay',
                                ),
                                snapshotUrl: widget.api.buildMediaUrl(
                                  '/api/cameras/${cam.id}/snapshot?overlay=$_overlay&live=1',
                                ),
                              )
                            : Image.network(
                                widget.api.buildMediaUrl(
                                  '/api/cameras/${cam.id}/snapshot?overlay=$_overlay&live=1',
                                ),
                                fit: BoxFit.contain,
                                errorBuilder: (_, __, ___) => const Center(
                                  child: Text('Tap Live to stream preview', style: TextStyle(fontSize: 12, color: Colors.white54)),
                                ),
                              ),
                      ),
                    ),
                    if (!noBarrier)
                      Padding(
                        padding: const EdgeInsets.all(10),
                        child: Row(
                          children: [
                            Expanded(
                              child: FilledButton.icon(
                                onPressed: () => _manualBarrier(cam.id, 'open'),
                                icon: const Icon(Icons.lock_open, size: 18),
                                label: const Text('Open Barrier'),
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
          const SizedBox(height: 6),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Recent Scans & Approvals',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
              ),
              TextButton.icon(
                onPressed: _openReportShareSheet,
                icon: const Icon(Icons.download, size: 16),
                label: const Text('Reports / Share'),
              ),
            ],
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                ChoiceChip(
                  label: Text('All (${mergedScans.length})'),
                  selected: _scanFilter == 'all',
                  onSelected: (_) => setState(() => _scanFilter = 'all'),
                ),
                const SizedBox(width: 6),
                ChoiceChip(
                  label: Text('Pending Approval ($pendingCount)'),
                  selected: _scanFilter == 'pending',
                  onSelected: (_) => setState(() => _scanFilter = 'pending'),
                ),
                const SizedBox(width: 6),
                ChoiceChip(
                  label: const Text('Verified'),
                  selected: _scanFilter == 'verified',
                  onSelected: (_) => setState(() => _scanFilter = 'verified'),
                ),
                const SizedBox(width: 6),
                ChoiceChip(
                  label: const Text('Unverified'),
                  selected: _scanFilter == 'unverified',
                  onSelected: (_) => setState(() => _scanFilter = 'unverified'),
                ),
              ],
            ),
          ),
          const SizedBox(height: 8),
          if (filteredScans.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(16),
                child: Text('No gate scan events match this filter.'),
              ),
            )
          else
            ...filteredScans.take(30).map((scan) {
              final denied = !scan.isVerified;
              final isPending = scan.scanStatus == 'PENDING_GUARD_CONFIRM' && scan.id != null;
              final isBusy = _busyScanId == scan.id;
              return Card(
                margin: const EdgeInsets.only(bottom: 8),
                color: isPending ? Colors.amber.withAlpha(22) : null,
                child: Column(
                  children: [
                    ListTile(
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
                        '${scan.cameraName} · ${scan.scanStatus} (${(scan.confidence * 100).round()}%)'
                        '${(scan.vehicleBrand != null && scan.vehicleBrand != 'Unknown') ? ' · ${scan.vehicleBrand}${scan.vehicleModel != null ? ' ${scan.vehicleModel}' : ''}' : ''}'
                        '\n${formatEdgeDateTime(scan.timestamp)}',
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
                    if (isPending)
                      Padding(
                        padding: const EdgeInsets.fromLTRB(12, 0, 12, 10),
                        child: Row(
                          children: [
                            Expanded(
                              child: FilledButton.icon(
                                onPressed: isBusy ? null : () => _guardDecision(scan.id!, true),
                                icon: const Icon(Icons.check_circle_outline, size: 16),
                                label: const Text('Approve & Open'),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: OutlinedButton.icon(
                                onPressed: isBusy ? null : () => _guardDecision(scan.id!, false),
                                icon: const Icon(Icons.cancel_outlined, size: 16),
                                label: const Text('Reject'),
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              );
            }),
        ],
      ),
    );
  }
}

extension _SafeSlice on String {
  String slice(int start, int end) => length >= end ? substring(start, end) : this;
}
