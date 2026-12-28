import 'package:flutter/material.dart';
import '../models/anpr_models.dart';
import '../services/api_service.dart';

class SettingsScreen extends StatefulWidget {
  final ApiService api;
  final bool wsConnected;
  final int syncRevision;
  final VoidCallback onLogout;
  final VoidCallback onServerUpdated;

  const SettingsScreen({
    super.key,
    required this.api,
    required this.wsConnected,
    this.syncRevision = 0,
    required this.onLogout,
    required this.onServerUpdated,
  });

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  HealthModel? _health;
  SystemSettingsModel? _settings;
  late final TextEditingController _urlCtrl;
  final _cooldownCtrl = TextEditingController(text: '10');
  final _currPassCtrl = TextEditingController();
  final _newPassCtrl = TextEditingController();
  String _barrierMode = 'MOCK';
  bool _loading = true;
  Map<String, dynamic>? _runtime;
  bool _canBio = false;
  bool _bioEnabled = false;
  bool _hasPin = false;

  @override
  void initState() {
    super.initState();
    _urlCtrl = TextEditingController(text: widget.api.serverUrl);
    _load();
  }

  @override
  void didUpdateWidget(covariant SettingsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.syncRevision != widget.syncRevision) {
      _load();
    }
  }

  @override
  void dispose() {
    _urlCtrl.dispose();
    _cooldownCtrl.dispose();
    _currPassCtrl.dispose();
    _newPassCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final h = await widget.api.getHealth();
      final s = await widget.api.getSettings();
      final rt = await widget.api.getRuntimeStatus().catchError((_) => <String, dynamic>{});
      final canBio = await widget.api.canUseDeviceLock();
      if (!mounted) return;
      setState(() {
        _health = h;
        _settings = s;
        _runtime = rt;
        _canBio = canBio;
        _bioEnabled = widget.api.deviceBiometricEnabled;
        _hasPin = widget.api.hasQuickPin;
        const modes = ['NONE', 'MOCK', 'USB_AND_HTTP', 'HTTP_RELAY', 'USB_RELAY'];
        _barrierMode = modes.contains(s.barrierMode) ? s.barrierMode : 'NONE';
        _cooldownCtrl.text = '${s.defaultCooldownSeconds}';
      });
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _promptSetQuickPin() async {
    final ctrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Set Quick Login PIN'),
        content: TextField(
          controller: ctrl,
          keyboardType: TextInputType.number,
          obscureText: true,
          maxLength: 6,
          decoration: const InputDecoration(labelText: '4-6 Digit PIN (leave blank to remove)'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save PIN')),
        ],
      ),
    );
    final val = ctrl.text.trim();
    ctrl.dispose();
    if (ok != true) return;
    await widget.api.setQuickPin(val.isEmpty ? null : val);
    if (!mounted) return;
    setState(() => _hasPin = widget.api.hasQuickPin);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(_hasPin ? 'Quick PIN saved' : 'Quick PIN removed')),
    );
  }

  Future<void> _saveSettings() async {
    await widget.api.updateSettings({
      'barrier_mode': _barrierMode,
      'simulation_mode': _barrierMode == 'MOCK',
      'default_cooldown_seconds': int.tryParse(_cooldownCtrl.text) ?? 10,
    });
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Edge Server settings updated')),
    );
    _load();
  }

  Future<void> _changePassword() async {
    try {
      await widget.api.changePassword(_currPassCtrl.text, _newPassCtrl.text);
      _currPassCtrl.clear();
      _newPassCtrl.clear();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Admin password updated')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Error: $e')));
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_loading && _settings == null) {
      return const Center(child: CircularProgressIndicator());
    }
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Edge Server Health & Versions', style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                Text('Mobile App: v${HealthModel.mobileAppVersion} · Edge Server: v${_health?.version ?? "-"}'),
                Text('CPU: ${_health?.cpuPercent ?? 0}% · RAM: ${_health?.memoryPercent ?? 0}%'),
                Text('SQLite WAL: ${_health?.walActive == true ? "ACTIVE" : "INACTIVE"} · AI: ${_health?.ocrReady == true ? "READY" : "LOADING"}'),
                Text('WebSocket Stream: ${widget.wsConnected ? "LIVE CONNECTED" : "RECONNECTING"}'),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('Server URL (Local IP / Remote Tunnel)',
                    style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                TextField(controller: _urlCtrl),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  children: [
                    OutlinedButton(
                      onPressed: () {
                        _urlCtrl.text = widget.api.localUrl;
                      },
                      child: const Text('Use Local Wi-Fi'),
                    ),
                    OutlinedButton(
                      onPressed: () {
                        _urlCtrl.text = widget.api.remoteUrl;
                      },
                      child: const Text('Use Remote HTTPS'),
                    ),
                    FilledButton(
                      onPressed: () async {
                        await widget.api.setServerUrl(
                          _urlCtrl.text,
                          isRemotePreset: _urlCtrl.text.startsWith('https://'),
                        );
                        widget.onServerUpdated();
                      },
                      child: const Text('Apply URL'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'System Control (${_runtime?['service_state'] ?? (_settings?.serviceEnabled == false ? "PAUSED" : "ACTIVE")})',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 6),
                Text('Last Restarted: ${formatEdgeDateTime(_runtime?['last_restarted_at']?.toString())}'),
                Text('Last Cache Cleared: ${formatEdgeDateTime(_runtime?['last_cache_cleared_at']?.toString())}'),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    FilledButton.tonalIcon(
                      onPressed: () async {
                        final st = _runtime?['service_state']?.toString() ?? 'ACTIVE';
                        await widget.api.toggleService(action: st == 'STOPPED' ? 'start' : 'stop');
                        _load();
                      },
                      icon: Icon((_runtime?['service_state'] == 'STOPPED') ? Icons.play_arrow : Icons.stop),
                      label: Text((_runtime?['service_state'] == 'STOPPED') ? 'Start' : 'Stop'),
                    ),
                    FilledButton.tonalIcon(
                      onPressed: () async {
                        final active = _settings?.serviceEnabled != false;
                        await widget.api.toggleService(action: active ? 'pause' : 'resume');
                        _load();
                      },
                      icon: Icon((_settings?.serviceEnabled == false) ? Icons.play_arrow : Icons.pause),
                      label: Text((_settings?.serviceEnabled == false) ? 'Resume' : 'Pause'),
                    ),
                    OutlinedButton.icon(
                      onPressed: () async {
                        final messenger = ScaffoldMessenger.of(context);
                        await widget.api.restartService();
                        if (!mounted) return;
                        messenger.showSnackBar(
                          const SnackBar(content: Text('Fresh restart & cache clear triggered')),
                        );
                        _load();
                      },
                      icon: const Icon(Icons.restart_alt),
                      label: const Text('Restart'),
                    ),
                    OutlinedButton.icon(
                      onPressed: () async {
                        await widget.api.clearSystemCaches();
                        _load();
                      },
                      icon: const Icon(Icons.cleaning_services_outlined),
                      label: const Text('Clear Cache'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('Quick Login & Device Security', style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 6),
                const Text(
                  'Requires Remember Me enabled on Login. Sessions auto-lock after 15m inactivity or closing app.',
                  style: TextStyle(fontSize: 11, color: Colors.white70),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Fingerprint / Device Lock Login', style: TextStyle(fontSize: 13)),
                  subtitle: Text(_canBio ? 'Use phone fingerprint or lock screen' : 'No device lock configured on phone'),
                  value: _bioEnabled && _canBio,
                  onChanged: _canBio
                      ? (v) async {
                          await widget.api.setDeviceBiometricEnabled(v);
                          if (mounted) setState(() => _bioEnabled = v);
                        }
                      : null,
                ),
                OutlinedButton.icon(
                  onPressed: _promptSetQuickPin,
                  icon: const Icon(Icons.pin),
                  label: Text(_hasPin ? 'Change / Remove Quick PIN' : 'Set 4-6 Digit Quick PIN'),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('Barrier Driver & Cooldown',
                    style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _barrierMode,
                  items: const ['NONE', 'MOCK', 'USB_AND_HTTP', 'HTTP_RELAY', 'USB_RELAY']
                      .map((m) => DropdownMenuItem(value: m, child: Text(m)))
                      .toList(),
                  onChanged: (v) {
                    if (v != null) setState(() => _barrierMode = v);
                  },
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _cooldownCtrl,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Default Cooldown (s)'),
                ),
                const SizedBox(height: 12),
                FilledButton(onPressed: _saveSettings, child: const Text('Save Settings')),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('Change Admin Password', style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                TextField(
                  controller: _currPassCtrl,
                  obscureText: true,
                  decoration: const InputDecoration(labelText: 'Current Password'),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _newPassCtrl,
                  obscureText: true,
                  decoration: const InputDecoration(labelText: 'New Password (min 6 chars)'),
                ),
                const SizedBox(height: 10),
                OutlinedButton(onPressed: _changePassword, child: const Text('Update Password')),
              ],
            ),
          ),
        ),
        const SizedBox(height: 14),
        FilledButton.tonalIcon(
          onPressed: widget.onLogout,
          icon: const Icon(Icons.logout),
          label: const Text('Sign Out'),
        ),
      ],
    );
  }
}
