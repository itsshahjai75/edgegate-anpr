import 'package:flutter/material.dart';
import '../services/api_service.dart';

class LoginScreen extends StatefulWidget {
  final ApiService api;
  final VoidCallback onLoginSuccess;
  final VoidCallback onServerSwitched;

  const LoginScreen({
    super.key,
    required this.api,
    required this.onLoginSuccess,
    required this.onServerSwitched,
  });

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _userCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  late final TextEditingController _urlCtrl;
  bool _isRemote = false;
  bool _loading = false;
  String? _statusMsg;
  String? _error;

  @override
  void initState() {
    super.initState();
    _isRemote = widget.api.serverUrl.startsWith('https://');
    _urlCtrl = TextEditingController(text: widget.api.serverUrl);
  }

  @override
  void dispose() {
    _userCtrl.dispose();
    _passCtrl.dispose();
    _urlCtrl.dispose();
    super.dispose();
  }

  Future<void> _switchMode(bool remote) async {
    setState(() {
      _isRemote = remote;
      _urlCtrl.text = remote ? widget.api.remoteUrl : widget.api.localUrl;
      _statusMsg = null;
      _error = null;
    });
    await widget.api.setServerUrl(_urlCtrl.text, isRemotePreset: remote);
    widget.onServerSwitched();
  }

  Future<void> _probeServer() async {
    setState(() {
      _error = null;
      _statusMsg = 'Checking server...';
    });
    try {
      await widget.api.setServerUrl(_urlCtrl.text, isRemotePreset: _isRemote);
      final health = await widget.api.getHealth();
      if (!mounted) return;
      setState(() {
        _statusMsg =
            'Connected (${health.walActive ? "WAL OK" : "DB OK"} · AI ${health.ocrReady ? "Ready" : "Loading"})';
      });
      widget.onServerSwitched();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _statusMsg = null;
        _error = 'Cannot reach ${_urlCtrl.text}: $e';
      });
    }
  }

  Future<void> _login() async {
    setState(() {
      _error = null;
      _loading = true;
    });
    try {
      await widget.api.setServerUrl(_urlCtrl.text, isRemotePreset: _isRemote);
      await widget.api.login(_userCtrl.text.trim(), _passCtrl.text);
      if (mounted) widget.onLoginSuccess();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: Card(
              child: Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Row(
                      children: [
                        Icon(Icons.shield, color: Color(0xFF10B981), size: 30),
                        SizedBox(width: 10),
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'EdgeGate ANPR',
                              style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
                            ),
                            Text(
                              'Local Wi-Fi & Remote Tunnel Console',
                              style: TextStyle(fontSize: 12, color: Colors.white60),
                            ),
                          ],
                        ),
                      ],
                    ),
                    const SizedBox(height: 16),
                    SegmentedButton<bool>(
                      segments: const [
                        ButtonSegment(
                          value: false,
                          icon: Icon(Icons.wifi, size: 16),
                          label: Text('Local Wi-Fi'),
                        ),
                        ButtonSegment(
                          value: true,
                          icon: Icon(Icons.public, size: 16),
                          label: Text('Remote HTTPS'),
                        ),
                      ],
                      selected: {_isRemote},
                      onSelectionChanged: (sel) => _switchMode(sel.first),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _urlCtrl,
                      decoration: InputDecoration(
                        labelText: _isRemote
                            ? 'Remote HTTPS Tunnel URL'
                            : 'Local Edge Server IP URL',
                        hintText: _isRemote
                            ? 'https://gate.yourdomain.com'
                            : 'http://192.168.1.100:18472',
                        suffixIcon: IconButton(
                          icon: const Icon(Icons.network_check),
                          onPressed: _probeServer,
                        ),
                      ),
                    ),
                    if (_statusMsg != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: Text(
                          _statusMsg!,
                          style: const TextStyle(fontSize: 12, color: Color(0xFF10B981)),
                        ),
                      ),
                    if (_error != null)
                      Container(
                        margin: const EdgeInsets.only(top: 10),
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: Colors.red.withAlpha(35),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: Colors.redAccent),
                        ),
                        child: Text(_error!, style: const TextStyle(fontSize: 12)),
                      ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _userCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Username',
                        prefixIcon: Icon(Icons.person_outline),
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _passCtrl,
                      obscureText: true,
                      decoration: const InputDecoration(
                        labelText: 'Password',
                        prefixIcon: Icon(Icons.lock_outline),
                      ),
                    ),
                    const SizedBox(height: 18),
                    FilledButton.icon(
                      onPressed: _loading ? null : _login,
                      icon: const Icon(Icons.login),
                      label: Text(_loading ? 'Signing in...' : 'Sign In'),
                    ),
                    const SizedBox(height: 12),
                    const Text(
                      'EdgeGate Mobile v2.1.2 · Subscription Licensed',
                      textAlign: TextAlign.center,
                      style: TextStyle(fontSize: 11, color: Colors.white54),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
