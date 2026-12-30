import 'dart:async';
import 'package:flutter/material.dart';
import 'models/anpr_models.dart';
import 'screens/cameras_screen.dart';
import 'screens/companies_screen.dart';
import 'screens/dashboard_screen.dart';
import 'screens/login_screen.dart';
import 'screens/settings_screen.dart';
import 'screens/setup_wizard_screen.dart';
import 'screens/vehicles_screen.dart';
import 'services/api_service.dart';
import 'services/notification_service.dart';
import 'services/ws_service.dart';
import 'widgets/app_toast.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const EdgeGateApp());
}

enum AppBootState { loading, setup, login, ready }

class EdgeGateApp extends StatefulWidget {
  const EdgeGateApp({super.key});

  @override
  State<EdgeGateApp> createState() => _EdgeGateAppState();
}

class _EdgeGateAppState extends State<EdgeGateApp> with WidgetsBindingObserver {
  final ApiService _api = ApiService();
  late final WsService _ws = WsService(_api);
  final NotificationService _notifications = NotificationService();

  AppBootState _boot = AppBootState.loading;
  int _tabIndex = 0;
  int _syncRevision = 0;
  bool _wsConnected = false;
  String _logoutNotice = '';
  DateTime _lastInteraction = DateTime.now();
  DateTime? _pausedAt;
  Timer? _idleTimer;
  final Map<int, String> _barrierStatuses = {};
  final List<ScanEventModel> _liveScans = [];
  StreamSubscription<Map<String, dynamic>>? _wsSub;
  StreamSubscription<bool>? _connSub;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _idleTimer = Timer.periodic(const Duration(seconds: 20), (_) => _checkInactivity());
    _bootstrap();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _idleTimer?.cancel();
    _wsSub?.cancel();
    _connSub?.cancel();
    _ws.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (_boot != AppBootState.ready) return;
    if (state == AppLifecycleState.paused) {
      _pausedAt = DateTime.now();
    } else if (state == AppLifecycleState.detached) {
      _logout(notice: 'Session closed when app exited.');
    } else if (state == AppLifecycleState.resumed) {
      final paused = _pausedAt;
      _pausedAt = null;
      if (paused != null && DateTime.now().difference(paused) >= const Duration(minutes: 2)) {
        _logout(notice: 'Session locked after leaving app screen.');
      } else {
        _checkInactivity();
      }
    }
  }

  void _bumpActivity() {
    _lastInteraction = DateTime.now();
  }

  void _checkInactivity() {
    if (_boot != AppBootState.ready) return;
    if (DateTime.now().difference(_lastInteraction) >= const Duration(minutes: 15)) {
      _logout(notice: 'Auto-logged out after 15 minutes of inactivity.');
    }
  }

  Future<void> _bootstrap() async {
    await _api.init();
    await _notifications.init();
    _wsSub = _ws.events.listen(_onWsEvent);
    _connSub = _ws.connectionState.listen((c) {
      if (mounted) setState(() => _wsConnected = c);
    });
    await _checkServerState();
  }

  Future<void> _checkServerState() async {
    setState(() => _boot = AppBootState.loading);
    try {
      final setup = await _api.getSetupStatus();
      if (setup.needsSetup) {
        _ws.stop();
        if (mounted) setState(() => _boot = AppBootState.setup);
        return;
      }
      if (!_api.hasToken) {
        _ws.stop();
        if (mounted) setState(() => _boot = AppBootState.login);
        return;
      }
      await _api.getMe();
      await _syncInitialBarriers();
      _ws.start();
      if (mounted) setState(() => _boot = AppBootState.ready);
    } catch (_) {
      _ws.stop();
      if (mounted) setState(() => _boot = AppBootState.login);
    }
  }

  Future<void> _syncInitialBarriers() async {
    try {
      final list = await _api.getBarrierStatuses();
      if (!mounted) return;
      setState(() {
        for (final b in list) {
          _barrierStatuses[b.cameraId] = b.status;
        }
      });
    } catch (_) {}
  }

  void _onWsEvent(Map<String, dynamic> payload) {
    final evt = payload['event']?.toString();
    if (evt == 'connected') {
      final barriers = (payload['barriers'] as List<dynamic>?) ?? <dynamic>[];
      setState(() {
        for (final b in barriers) {
          final map = b as Map<String, dynamic>;
          final cid = (map['camera_id'] as num?)?.toInt();
          if (cid != null) {
            _barrierStatuses[cid] = map['status']?.toString() ?? 'CLOSED';
          }
        }
      });
      return;
    }

    if (evt == 'barrier_status') {
      final cid = (payload['camera_id'] as num?)?.toInt();
      if (cid != null && mounted) {
        setState(() {
          _barrierStatuses[cid] = payload['status']?.toString() ?? 'CLOSED';
        });
      }
      return;
    }

    if (evt == 'service_status' || evt == 'settings_updated' || evt == 'data_sync' || evt == 'camera_status') {
      if (mounted) {
        setState(() => _syncRevision++);
      }
      return;
    }

    if (evt == 'scan_updated') {
      final scan = ScanEventModel.fromJson(payload);
      if (mounted) {
        setState(() {
          _syncRevision++;
          final idx = _liveScans.indexWhere((s) => s.id != null && s.id == scan.id);
          if (idx >= 0) {
            _liveScans[idx] = scan;
          } else {
            _liveScans.insert(0, scan);
          }
        });
      }
      return;
    }

    if (evt == 'scan_event') {
      final scan = ScanEventModel.fromJson(payload);
      if (mounted) {
        setState(() {
          _liveScans.insert(0, scan);
          if (_liveScans.length > 40) _liveScans.removeLast();
          if (scan.cameraId != null) {
            _barrierStatuses[scan.cameraId!] = scan.barrierAction;
          }
        });
      }
      _notifications.showScanNotification(scan);
    }
  }

  Future<void> _logout({String notice = ''}) async {
    _ws.stop();
    await _api.clearToken();
    if (mounted) {
      setState(() {
        _logoutNotice = notice;
        _boot = AppBootState.login;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = ThemeData(
      useMaterial3: true,
      brightness: Brightness.dark,
      colorSchemeSeed: const Color(0xFF10B981),
      scaffoldBackgroundColor: const Color(0xFF020617),
    );

    Widget home;
    switch (_boot) {
      case AppBootState.loading:
        home = const Scaffold(
          body: Center(child: CircularProgressIndicator()),
        );
        break;
      case AppBootState.setup:
        home = SetupWizardScreen(
          api: _api,
          onSetupCompleted: _checkServerState,
          onServerChanged: _checkServerState,
        );
        break;
      case AppBootState.login:
        home = LoginScreen(
          api: _api,
          logoutNotice: _logoutNotice,
          onLoginSuccess: () {
            _logoutNotice = '';
            _lastInteraction = DateTime.now();
            _checkServerState();
          },
          onServerSwitched: _checkServerState,
        );
        break;
      case AppBootState.ready:
        final pages = [
          DashboardScreen(
            api: _api,
            barrierStatuses: _barrierStatuses,
            liveScans: _liveScans,
            syncRevision: _syncRevision,
          ),
          VehiclesScreen(api: _api, syncRevision: _syncRevision),
          CompaniesScreen(api: _api),
          CamerasScreen(api: _api, syncRevision: _syncRevision),
          SettingsScreen(
            api: _api,
            wsConnected: _wsConnected,
            syncRevision: _syncRevision,
            onLogout: _logout,
            onServerUpdated: _checkServerState,
          ),
        ];
        home = Scaffold(
          appBar: AppBar(
            title: const Text('EdgeGate ANPR'),
            actions: [
              Padding(
                padding: const EdgeInsets.only(right: 14),
                child: Row(
                  children: [
                    Icon(
                      _wsConnected ? Icons.wifi : Icons.wifi_off,
                      size: 18,
                      color: _wsConnected ? const Color(0xFF10B981) : Colors.amber,
                    ),
                    const SizedBox(width: 4),
                    Text(
                      _wsConnected ? 'Live' : 'Syncing',
                      style: const TextStyle(fontSize: 12),
                    ),
                  ],
                ),
              ),
            ],
          ),
          body: pages[_tabIndex],
          bottomNavigationBar: NavigationBar(
            selectedIndex: _tabIndex,
            onDestinationSelected: (idx) => setState(() => _tabIndex = idx),
            destinations: const [
              NavigationDestination(icon: Icon(Icons.dashboard_outlined), label: 'Live'),
              NavigationDestination(icon: Icon(Icons.directions_car_outlined), label: 'Vehicles'),
              NavigationDestination(icon: Icon(Icons.business_outlined), label: 'Logos'),
              NavigationDestination(icon: Icon(Icons.videocam_outlined), label: 'Cameras'),
              NavigationDestination(icon: Icon(Icons.settings_outlined), label: 'Settings'),
            ],
          ),
        );
        break;
    }

    return Listener(
      onPointerDown: (_) => _bumpActivity(),
      onPointerMove: (_) => _bumpActivity(),
      child: MaterialApp(
        navigatorKey: AppToast.navigatorKey,
        title: 'EdgeGate ANPR',
        debugShowCheckedModeBanner: false,
        theme: theme,
        home: home,
      ),
    );
  }
}
