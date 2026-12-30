import 'package:flutter/material.dart';
import '../services/api_service.dart';

class LoginScreen extends StatefulWidget {
  final ApiService api;
  final String logoutNotice;
  final VoidCallback onLoginSuccess;
  final VoidCallback onServerSwitched;

  const LoginScreen({
    super.key,
    required this.api,
    this.logoutNotice = '',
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
  bool _rememberMe = false;
  bool _obscurePass = true;
  bool _canDeviceLock = false;
  bool _loading = false;
  String? _statusMsg;
  String? _error;

  @override
  void initState() {
    super.initState();
    _isRemote = widget.api.serverUrl.startsWith('https://');
    _urlCtrl = TextEditingController(text: widget.api.serverUrl);
    _rememberMe = widget.api.rememberMe;
    if (_rememberMe) {
      _userCtrl.text = widget.api.savedUsername;
      _passCtrl.text = widget.api.savedPassword;
    }
    _checkBiometric();
  }

  Future<void> _checkBiometric() async {
    final can = await widget.api.canUseDeviceLock();
    if (mounted) {
      setState(() => _canDeviceLock = can);
    }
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

  Future<void> _autoConnect() async {
    setState(() {
      _error = null;
      _statusMsg = 'Checking Local Wi-Fi & Remote Internet URL...';
    });
    try {
      final resolved = await widget.api.autoResolveServerUrl();
      if (!mounted) return;
      setState(() {
        _urlCtrl.text = resolved;
        _isRemote = resolved.startsWith('https://');
        _statusMsg = 'Connected automatically to $resolved';
      });
      widget.onServerSwitched();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _statusMsg = null;
        _error = e.toString();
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
      try {
        await widget.api.login(_userCtrl.text.trim(), _passCtrl.text);
      } catch (_) {
        // Automatic failover to Remote HTTPS or Local Wi-Fi if user moved between Wi-Fi & 4G/5G
        await widget.api.autoResolveServerUrl();
        _urlCtrl.text = widget.api.serverUrl;
        await widget.api.login(_userCtrl.text.trim(), _passCtrl.text);
      }
      await widget.api.saveRememberedCredentials(
        _userCtrl.text.trim(),
        _passCtrl.text,
        _rememberMe,
      );
      if (mounted) widget.onLoginSuccess();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _unlockWithDeviceBiometric() async {
    setState(() {
      _error = null;
      _loading = true;
    });
    try {
      final passed = await widget.api.authenticateWithDeviceLock();
      if (!passed) {
        if (mounted) setState(() => _error = 'Fingerprint / device unlock cancelled.');
        return;
      }
      await widget.api.setServerUrl(_urlCtrl.text, isRemotePreset: _isRemote);
      await widget.api.quickLoginWithSavedCredentials();
      if (mounted) widget.onLoginSuccess();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _openForgotPasswordDialog() async {
    final userCtrl = TextEditingController(text: _userCtrl.text.trim());
    final otpCtrl = TextEditingController();
    final newPassCtrl = TextEditingController();
    bool otpRequested = false;
    bool busy = false;
    String info = '';
    String err = '';

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          title: const Text('Forgot Password (OTP Reset)'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                TextField(
                  controller: userCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Username / Registered Mobile',
                  ),
                ),
                if (otpRequested) ...[
                  const SizedBox(height: 10),
                  TextField(
                    controller: otpCtrl,
                    keyboardType: TextInputType.number,
                    maxLength: 6,
                    decoration: const InputDecoration(labelText: '6-Digit Authorization OTP'),
                  ),
                  const SizedBox(height: 6),
                  TextField(
                    controller: newPassCtrl,
                    obscureText: true,
                    decoration: const InputDecoration(labelText: 'New Password (min 6 chars)'),
                  ),
                ],
                if (info.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Text(info, style: const TextStyle(fontSize: 12, color: Color(0xFF10B981))),
                  ),
                if (err.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Text(err, style: const TextStyle(fontSize: 12, color: Colors.redAccent)),
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
            if (!otpRequested)
              FilledButton(
                onPressed: busy
                    ? null
                    : () async {
                        setDlg(() {
                          busy = true;
                          err = '';
                        });
                        try {
                          await widget.api.setServerUrl(_urlCtrl.text, isRemotePreset: _isRemote);
                          final msg = await widget.api.forgotPassword(userCtrl.text);
                          setDlg(() {
                            otpRequested = true;
                            info = msg;
                          });
                        } catch (e) {
                          setDlg(() => err = e.toString());
                        } finally {
                          setDlg(() => busy = false);
                        }
                      },
                child: Text(busy ? 'Sending...' : 'Request OTP'),
              )
            else
              FilledButton(
                onPressed: busy
                    ? null
                    : () async {
                        setDlg(() {
                          busy = true;
                          err = '';
                        });
                        try {
                          final msg = await widget.api.resetPasswordWithOtp(
                            userCtrl.text,
                            otpCtrl.text,
                            newPassCtrl.text,
                          );
                          if (!mounted) return;
                          _userCtrl.text = userCtrl.text.trim();
                          _passCtrl.clear();
                          setState(() => _statusMsg = msg);
                          if (ctx.mounted) Navigator.pop(ctx);
                        } catch (e) {
                          setDlg(() => err = e.toString());
                        } finally {
                          setDlg(() => busy = false);
                        }
                      },
                child: Text(busy ? 'Resetting...' : 'Reset Password'),
              ),
          ],
        ),
      ),
    );
    userCtrl.dispose();
    otpCtrl.dispose();
    newPassCtrl.dispose();
  }

  Future<void> _unlockWithPin() async {
    final pinCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Quick PIN Unlock'),
        content: TextField(
          controller: pinCtrl,
          keyboardType: TextInputType.number,
          obscureText: true,
          maxLength: 6,
          autofocus: true,
          decoration: const InputDecoration(
            labelText: 'Enter 4-6 Digit Quick PIN',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Unlock'),
          ),
        ],
      ),
    );
    final entered = pinCtrl.text.trim();
    pinCtrl.dispose();
    if (ok != true) return;
    if (!widget.api.verifyQuickPin(entered)) {
      setState(() => _error = 'Incorrect Quick PIN.');
      return;
    }
    setState(() {
      _error = null;
      _loading = true;
    });
    try {
      await widget.api.setServerUrl(_urlCtrl.text, isRemotePreset: _isRemote);
      await widget.api.quickLoginWithSavedCredentials();
      if (mounted) widget.onLoginSuccess();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final hasSavedCreds = widget.api.savedUsername.isNotEmpty && widget.api.savedPassword.isNotEmpty;
    final showBioBtn = hasSavedCreds && widget.api.deviceBiometricEnabled && _canDeviceLock;
    final showPinBtn = hasSavedCreds && widget.api.hasQuickPin;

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
                            ? 'Remote HTTPS Tunnel URL (Mobile Data)'
                            : 'Local Edge Server IP URL (Gate Wi-Fi)',
                        hintText: _isRemote
                            ? 'https://gate.yourdomain.com'
                            : 'http://192.168.1.100:18472',
                        suffixIcon: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            IconButton(
                              tooltip: 'Auto-Detect Best Server (Wi-Fi / Mobile Net)',
                              icon: const Icon(Icons.sync_alt),
                              onPressed: _autoConnect,
                            ),
                            IconButton(
                              tooltip: 'Test Connection',
                              icon: const Icon(Icons.network_check),
                              onPressed: _probeServer,
                            ),
                          ],
                        ),
                      ),
                    ),
                    if (widget.logoutNotice.isNotEmpty && _error == null)
                      Container(
                        margin: const EdgeInsets.only(top: 10),
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: Colors.amber.withAlpha(30),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: Colors.amber),
                        ),
                        child: Text(
                          widget.logoutNotice,
                          style: const TextStyle(fontSize: 12, color: Colors.amber),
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
                    AutofillGroup(
                      child: Column(
                        children: [
                          TextField(
                            controller: _userCtrl,
                            autofillHints: const [AutofillHints.username],
                            decoration: const InputDecoration(
                              labelText: 'Username',
                              prefixIcon: Icon(Icons.person_outline),
                            ),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: _passCtrl,
                            obscureText: _obscurePass,
                            autofillHints: const [AutofillHints.password],
                            decoration: InputDecoration(
                              labelText: 'Password',
                              prefixIcon: const Icon(Icons.lock_outline),
                              suffixIcon: IconButton(
                                icon: Icon(_obscurePass ? Icons.visibility : Icons.visibility_off),
                                onPressed: () => setState(() => _obscurePass = !_obscurePass),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 6),
                    CheckboxListTile(
                      contentPadding: EdgeInsets.zero,
                      dense: true,
                      value: _rememberMe,
                      onChanged: (v) {
                        setState(() => _rememberMe = v ?? false);
                      },
                      title: const Text(
                        'Remember Me (Save ID & Password)',
                        style: TextStyle(fontSize: 12),
                      ),
                    ),
                    const SizedBox(height: 10),
                    FilledButton.icon(
                      onPressed: _loading ? null : _login,
                      icon: const Icon(Icons.login),
                      label: Text(_loading ? 'Signing in...' : 'Sign In'),
                    ),
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton(
                        onPressed: _loading ? null : _openForgotPasswordDialog,
                        child: const Text('Forgot Password? (Reset via OTP)', style: TextStyle(fontSize: 12)),
                      ),
                    ),
                    if (showBioBtn || showPinBtn) ...[
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          if (showBioBtn)
                            Expanded(
                              child: OutlinedButton.icon(
                                onPressed: _loading ? null : _unlockWithDeviceBiometric,
                                icon: const Icon(Icons.fingerprint),
                                label: const Text('Fingerprint / Lock'),
                              ),
                            ),
                          if (showBioBtn && showPinBtn) const SizedBox(width: 8),
                          if (showPinBtn)
                            Expanded(
                              child: OutlinedButton.icon(
                                onPressed: _loading ? null : _unlockWithPin,
                                icon: const Icon(Icons.pin),
                                label: const Text('Quick PIN'),
                              ),
                            ),
                        ],
                      ),
                    ],
                    const SizedBox(height: 12),
                    const Text(
                      'EdgeGate Mobile v2.1.10 · Auto-locks on Idle/Exit',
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
