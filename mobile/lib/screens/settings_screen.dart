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
      if (!mounted) return;
      setState(() {
        _health = h;
        _settings = s;
        const modes = ['NONE', 'MOCK', 'USB_AND_HTTP', 'HTTP_RELAY', 'USB_RELAY'];
        _barrierMode = modes.contains(s.barrierMode) ? s.barrierMode : 'NONE';
        _cooldownCtrl.text = '${s.defaultCooldownSeconds}';
      });
    } finally {
      if (mounted) setState(() => _loading = false);
    }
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
                  'Master EdgeGate Service: ${_settings?.serviceEnabled == false ? "PAUSED" : "ACTIVE"}',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 6),
                const Text(
                  'Pause in 1 tap after a demo, for billing lock, or to prevent clashing with another ANPR setup.',
                  style: TextStyle(fontSize: 12, color: Colors.white70),
                ),
                const SizedBox(height: 10),
                FilledButton.tonalIcon(
                  onPressed: () async {
                    final next = _settings?.serviceEnabled == false;
                    await widget.api.toggleService(
                      enabled: next,
                      reason: next ? '' : 'Paused from Mobile Admin',
                    );
                    _load();
                  },
                  icon: Icon(_settings?.serviceEnabled == false
                      ? Icons.play_arrow
                      : Icons.pause),
                  label: Text(_settings?.serviceEnabled == false
                      ? 'Resume EdgeGate Service'
                      : 'Pause EdgeGate Service'),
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
