import 'dart:async';
import 'package:flutter/material.dart';
import 'services/resident_api.dart';
import 'services/resident_realtime.dart';
import 'resident_toast.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final api = ResidentApiService();
  await api.init();
  final notifications = ResidentNotificationService();
  await notifications.init();
  runApp(EdgeGateResidentApp(api: api, notifications: notifications));
}

class EdgeGateResidentApp extends StatefulWidget {
  final ResidentApiService api;
  final ResidentNotificationService notifications;

  const EdgeGateResidentApp({
    super.key,
    required this.api,
    required this.notifications,
  });

  @override
  State<EdgeGateResidentApp> createState() => _EdgeGateResidentAppState();
}

class _EdgeGateResidentAppState extends State<EdgeGateResidentApp> with WidgetsBindingObserver {
  late bool _loggedIn;
  String _logoutNotice = '';
  DateTime _lastActivity = DateTime.now();
  DateTime? _pausedAt;
  Timer? _idleTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _loggedIn = widget.api.hasToken;
    _idleTimer = Timer.periodic(const Duration(seconds: 20), (_) {
      if (_loggedIn && DateTime.now().difference(_lastActivity) >= const Duration(minutes: 15)) {
        _doLogout('Session locked after 15 minutes of inactivity.');
      }
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _idleTimer?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!_loggedIn) return;
    if (state == AppLifecycleState.paused) {
      _pausedAt = DateTime.now();
    } else if (state == AppLifecycleState.detached) {
      _doLogout('Session ended when app closed.');
    } else if (state == AppLifecycleState.resumed) {
      final p = _pausedAt;
      _pausedAt = null;
      if (p != null && DateTime.now().difference(p) >= const Duration(minutes: 2)) {
        _doLogout('Session locked after leaving app screen.');
      }
    }
  }

  Future<void> _doLogout([String notice = '']) async {
    await widget.api.setToken(null);
    if (mounted) {
      setState(() {
        _logoutNotice = notice;
        _loggedIn = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Listener(
      onPointerDown: (_) => _lastActivity = DateTime.now(),
      child: MaterialApp(
        navigatorKey: ResidentToast.navigatorKey,
        title: 'EdgeGate Resident',
        debugShowCheckedModeBanner: false,
        theme: ThemeData.dark(useMaterial3: true).copyWith(
          colorScheme: ColorScheme.fromSeed(
            seedColor: const Color(0xFF10B981),
            brightness: Brightness.dark,
          ),
          scaffoldBackgroundColor: const Color(0xFF020617),
        ),
        home: _loggedIn
            ? ResidentHomeScreen(
                api: widget.api,
                notifications: widget.notifications,
                onLogout: () => _doLogout(''),
              )
            : ResidentLoginScreen(
                api: widget.api,
                logoutNotice: _logoutNotice,
                onLoginSuccess: () => setState(() {
                  _logoutNotice = '';
                  _lastActivity = DateTime.now();
                  _loggedIn = true;
                }),
              ),
      ),
    );
  }
}

class ResidentLoginScreen extends StatefulWidget {
  final ResidentApiService api;
  final String logoutNotice;
  final VoidCallback onLoginSuccess;

  const ResidentLoginScreen({
    super.key,
    required this.api,
    this.logoutNotice = '',
    required this.onLoginSuccess,
  });

  @override
  State<ResidentLoginScreen> createState() => _ResidentLoginScreenState();
}

class _ResidentLoginScreenState extends State<ResidentLoginScreen> {
  late final TextEditingController _serverCtrl;
  final _userCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  bool _isRemote = false;
  bool _rememberMe = false;
  bool _loading = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _serverCtrl = TextEditingController(text: widget.api.serverUrl);
    _isRemote = widget.api.serverUrl.startsWith('https://');
    _rememberMe = widget.api.rememberMe;
    if (_rememberMe) {
      _userCtrl.text = widget.api.savedUsername;
      _passCtrl.text = widget.api.savedPassword;
    }
  }

  Future<void> _openForgotDialog() async {
    final idCtrl = TextEditingController(text: _userCtrl.text.trim());
    final otpCtrl = TextEditingController();
    final passCtrl = TextEditingController();
    bool otpSent = false;
    bool busy = false;
    String info = '';
    String err = '';

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          title: const Text('Forgot PIN / Password'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: idCtrl,
                  decoration: const InputDecoration(labelText: 'Mobile Number / Username'),
                ),
                if (otpSent) ...[
                  const SizedBox(height: 10),
                  TextField(
                    controller: otpCtrl,
                    keyboardType: TextInputType.number,
                    maxLength: 6,
                    decoration: const InputDecoration(labelText: '6-Digit Admin OTP'),
                  ),
                  TextField(
                    controller: passCtrl,
                    obscureText: true,
                    decoration: const InputDecoration(labelText: 'New PIN / Password (min 6 chars)'),
                  ),
                ],
                if (info.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(info, style: const TextStyle(fontSize: 12, color: Color(0xFF10B981))),
                  ),
                if (err.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(err, style: const TextStyle(fontSize: 12, color: Colors.redAccent)),
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
            if (!otpSent)
              FilledButton(
                onPressed: busy
                    ? null
                    : () async {
                        setDlg(() {
                          busy = true;
                          err = '';
                        });
                        try {
                          await widget.api.setServerUrl(_serverCtrl.text, isRemotePreset: _isRemote);
                          final msg = await widget.api.forgotPassword(idCtrl.text);
                          setDlg(() {
                            otpSent = true;
                            info = msg;
                          });
                        } catch (e) {
                          setDlg(() => err = e.toString().replaceFirst('Exception: ', ''));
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
                          await widget.api.resetPasswordWithOtp(idCtrl.text, otpCtrl.text, passCtrl.text);
                          if (mounted) {
                            _userCtrl.text = idCtrl.text.trim();
                            _passCtrl.clear();
                          }
                          if (ctx.mounted) Navigator.pop(ctx);
                        } catch (e) {
                          setDlg(() => err = e.toString().replaceFirst('Exception: ', ''));
                        } finally {
                          setDlg(() => busy = false);
                        }
                      },
                child: Text(busy ? 'Updating...' : 'Reset Password'),
              ),
          ],
        ),
      ),
    );
    idCtrl.dispose();
    otpCtrl.dispose();
    passCtrl.dispose();
  }

  Future<void> _submit() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      await widget.api.setServerUrl(_serverCtrl.text, isRemotePreset: _isRemote);
      try {
        await widget.api.login(_userCtrl.text, _passCtrl.text);
      } catch (_) {
        await widget.api.autoResolveServerUrl();
        _serverCtrl.text = widget.api.serverUrl;
        await widget.api.login(_userCtrl.text, _passCtrl.text);
      }
      await widget.api.saveRememberedCredentials(_userCtrl.text.trim(), _passCtrl.text, _rememberMe);
      widget.onLoginSuccess();
    } catch (e) {
      setState(() => _error = e.toString().replaceFirst('Exception: ', ''));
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
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Card(
                color: const Color(0xFF0F172A),
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const Icon(Icons.directions_car_filled, size: 48, color: Color(0xFF10B981)),
                      const SizedBox(height: 12),
                      const Text(
                        'EdgeGate Resident',
                        textAlign: TextAlign.center,
                        style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 6),
                      const Text(
                        'Live Check-In & Check-Out Alerts Anywhere (Wi-Fi / Mobile Net)',
                        textAlign: TextAlign.center,
                        style: TextStyle(fontSize: 12, color: Colors.white60),
                      ),
                      const SizedBox(height: 16),
                      SegmentedButton<bool>(
                        segments: const [
                          ButtonSegment(value: false, icon: Icon(Icons.wifi, size: 15), label: Text('Gate Wi-Fi')),
                          ButtonSegment(value: true, icon: Icon(Icons.public, size: 15), label: Text('Internet HTTPS')),
                        ],
                        selected: {_isRemote},
                        onSelectionChanged: (sel) {
                          setState(() {
                            _isRemote = sel.first;
                            _serverCtrl.text = _isRemote
                                ? (widget.api.remoteUrl.isNotEmpty ? widget.api.remoteUrl : 'https://')
                                : widget.api.localUrl;
                          });
                        },
                      ),
                      const SizedBox(height: 14),
                      if (widget.logoutNotice.isNotEmpty && _error == null)
                        Container(
                          margin: const EdgeInsets.only(bottom: 10),
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: Colors.amber.withValues(alpha: 0.15),
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Text(widget.logoutNotice, style: const TextStyle(color: Colors.amber, fontSize: 12)),
                        ),
                      if (_error != null)
                        Container(
                          margin: const EdgeInsets.only(bottom: 12),
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: Colors.red.withValues(alpha: 0.15),
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Text(_error!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
                        ),
                      TextField(
                        controller: _serverCtrl,
                        decoration: InputDecoration(
                          labelText: _isRemote ? 'Remote HTTPS Internet URL' : 'Local Gate Wi-Fi URL',
                          border: const OutlineInputBorder(),
                        ),
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: _userCtrl,
                        decoration: const InputDecoration(
                          labelText: 'Mobile Number / Username',
                          border: OutlineInputBorder(),
                        ),
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: _passCtrl,
                        obscureText: true,
                        decoration: const InputDecoration(
                          labelText: 'PIN / Password',
                          border: OutlineInputBorder(),
                        ),
                      ),
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        dense: true,
                        value: _rememberMe,
                        onChanged: (v) => setState(() => _rememberMe = v ?? false),
                        title: const Text('Remember Me (Autofill)', style: TextStyle(fontSize: 12)),
                      ),
                      const SizedBox(height: 12),
                      FilledButton(
                        onPressed: _loading ? null : _submit,
                        child: Text(_loading ? 'Signing in...' : 'Sign In'),
                      ),
                      Align(
                        alignment: Alignment.centerRight,
                        child: TextButton(
                          onPressed: _loading ? null : _openForgotDialog,
                          child: const Text('Forgot Password? (Reset via OTP)', style: TextStyle(fontSize: 12)),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class ResidentHomeScreen extends StatefulWidget {
  final ResidentApiService api;
  final ResidentNotificationService notifications;
  final VoidCallback onLogout;

  const ResidentHomeScreen({
    super.key,
    required this.api,
    required this.notifications,
    required this.onLogout,
  });

  @override
  State<ResidentHomeScreen> createState() => _ResidentHomeScreenState();
}

class _ResidentHomeScreenState extends State<ResidentHomeScreen> {
  late final ResidentWsService _ws;
  StreamSubscription? _sub;
  Map<String, dynamic>? _profile;
  List<Map<String, dynamic>> _logs = [];
  String _filterType = ''; // '' | 'ENTRY' | 'EXIT'
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _ws = ResidentWsService(widget.api);
    _loadData();
    _ws.start();
    _sub = _ws.events.listen((evt) {
      if (evt['event'] == 'scan_event') {
        widget.notifications.showVehicleAlert(evt);
        _loadData();
      }
    });
  }

  @override
  void dispose() {
    _sub?.cancel();
    _ws.dispose();
    super.dispose();
  }

  Future<void> _loadData() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final profile = await widget.api.getProfile();
      final logs = await widget.api.getLogs(cameraType: _filterType.isEmpty ? null : _filterType);
      if (mounted) {
        setState(() {
          _profile = profile;
          _logs = logs;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Color _tierColor(double confidence) {
    final pct = confidence * 100;
    if (pct > 80) return const Color(0xFF10B981);
    if (pct >= 50) return const Color(0xFFF59E0B);
    return const Color(0xFFEF4444);
  }

  @override
  Widget build(BuildContext context) {
    final vehicles = (_profile?['vehicles'] as List?)?.cast<Map<String, dynamic>>() ?? [];

    return Scaffold(
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(_profile?['name'] ?? 'My Vehicles', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            if (_profile != null)
              Text(
                'Flat ${_profile!['flat_number']} · ${_profile!['mobile_number']}',
                style: const TextStyle(fontSize: 11, color: Colors.white60),
              ),
          ],
        ),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _loadData),
          IconButton(icon: const Icon(Icons.logout), onPressed: widget.onLogout),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _loadData,
        child: ListView(
          padding: const EdgeInsets.all(14),
          children: [
            if (_error != null)
              Card(
                color: Colors.red.withValues(alpha: 0.15),
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Text(_error!, style: const TextStyle(color: Colors.redAccent)),
                ),
              ),
            if (vehicles.isNotEmpty) ...[
              const Text('Registered Vehicles', style: TextStyle(fontSize: 12, color: Colors.white70, fontWeight: FontWeight.w600)),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: vehicles
                    .map(
                      (v) => Chip(
                        avatar: const Icon(Icons.directions_car, size: 16, color: Color(0xFF10B981)),
                        label: Text(
                          '${v['plate_number']} (${v['vehicle_type'] ?? 'Car'})',
                          style: const TextStyle(fontWeight: FontWeight.bold, fontFamily: 'monospace'),
                        ),
                      ),
                    )
                    .toList(),
              ),
              const SizedBox(height: 14),
            ],
            Row(
              children: [
                ChoiceChip(
                  label: const Text('All'),
                  selected: _filterType == '',
                  onSelected: (_) {
                    setState(() => _filterType = '');
                    _loadData();
                  },
                ),
                const SizedBox(width: 8),
                ChoiceChip(
                  label: const Text('Check-In'),
                  selected: _filterType == 'ENTRY',
                  onSelected: (_) {
                    setState(() => _filterType = 'ENTRY');
                    _loadData();
                  },
                ),
                const SizedBox(width: 8),
                ChoiceChip(
                  label: const Text('Check-Out'),
                  selected: _filterType == 'EXIT',
                  onSelected: (_) {
                    setState(() => _filterType = 'EXIT');
                    _loadData();
                  },
                ),
              ],
            ),
            const SizedBox(height: 12),
            if (_loading)
              const Padding(
                padding: EdgeInsets.all(32),
                child: Center(child: CircularProgressIndicator()),
              )
            else if (_logs.isEmpty)
              const Padding(
                padding: EdgeInsets.all(32),
                child: Center(
                  child: Text('No check-in or check-out events recorded yet.', style: TextStyle(color: Colors.white54)),
                ),
              )
            else
              ..._logs.map((log) {
                final conf = ((log['confidence'] ?? 0) as num).toDouble();
                final pct = (conf * 100).round();
                final isExit = log['camera_type'] == 'EXIT';
                final borderColor = _tierColor(conf);
                final snapUrl = widget.api.buildMediaUrl(log['snapshot_url'] as String?);
                final plateCropUrl = widget.api.buildMediaUrl(log['plate_crop_url'] as String?);

                return Card(
                  color: const Color(0xFF0F172A),
                  margin: const EdgeInsets.only(bottom: 12),
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                              decoration: BoxDecoration(
                                border: Border.all(color: borderColor, width: 2),
                                borderRadius: BorderRadius.circular(8),
                                color: borderColor.withValues(alpha: 0.14),
                              ),
                              child: Text(
                                '${log['plate_number'] ?? '-'}',
                                style: const TextStyle(fontWeight: FontWeight.bold, fontFamily: 'monospace', fontSize: 15),
                              ),
                            ),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                              decoration: BoxDecoration(
                                color: (isExit ? Colors.amber : Colors.lightBlue).withValues(alpha: 0.18),
                                borderRadius: BorderRadius.circular(6),
                              ),
                              child: Text(
                                isExit ? 'CHECK-OUT' : 'CHECK-IN',
                                style: TextStyle(
                                  fontSize: 11,
                                  fontWeight: FontWeight.bold,
                                  color: isExit ? Colors.amberAccent : Colors.lightBlueAccent,
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Text(
                          '${log['camera_name']} · ${formatResidentDateTime(log['timestamp']?.toString())} · $pct% Accuracy',
                          style: const TextStyle(fontSize: 11, color: Colors.white70),
                        ),
                        const SizedBox(height: 8),
                        if (snapUrl.isNotEmpty)
                          Row(
                            children: [
                              Expanded(
                                flex: 2,
                                child: ClipRRect(
                                  borderRadius: BorderRadius.circular(8),
                                  child: Image.network(snapUrl, height: 110, fit: BoxFit.cover),
                                ),
                              ),
                              if (plateCropUrl.isNotEmpty) ...[
                                const SizedBox(width: 8),
                                Expanded(
                                  flex: 1,
                                  child: ClipRRect(
                                    borderRadius: BorderRadius.circular(8),
                                    child: Image.network(plateCropUrl, height: 110, fit: BoxFit.cover),
                                  ),
                                ),
                              ],
                            ],
                          ),
                      ],
                    ),
                  ),
                );
              }),
          ],
        ),
      ),
    );
  }
}
