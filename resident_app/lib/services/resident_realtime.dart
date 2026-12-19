import 'dart:async';
import 'dart:convert';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:web_socket_channel/web_socket_channel.dart';
import 'resident_api.dart';

class ResidentNotificationService {
  final FlutterLocalNotificationsPlugin _plugin = FlutterLocalNotificationsPlugin();
  bool _initialized = false;
  int _counter = 1;

  Future<void> init() async {
    if (_initialized) return;
    const androidInit = AndroidInitializationSettings('@mipmap/ic_launcher');
    await _plugin.initialize(const InitializationSettings(android: androidInit));
    final android = _plugin.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();
    await android?.requestNotificationsPermission();
    await android?.createNotificationChannel(
      const AndroidNotificationChannel(
        'resident_gate_alerts',
        'Vehicle Check-In / Check-Out Alerts',
        description: 'Real-time alerts when your vehicle enters or exits the gate',
        importance: Importance.high,
        playSound: true,
      ),
    );
    _initialized = true;
  }

  Future<void> showVehicleAlert(Map<String, dynamic> event) async {
    if (!_initialized) return;
    final plate = event['detected_text'] ?? 'Your Vehicle';
    final isExit = (event['camera_type'] ?? 'ENTRY') == 'EXIT';
    final actionLabel = isExit ? 'CHECK-OUT (EXIT)' : 'CHECK-IN (ENTRY)';
    final cam = event['camera_name'] ?? 'Gate';
    final confPct = (((event['confidence'] ?? 0) as num) * 100).round();

    _counter += 1;
    await _plugin.show(
      _counter,
      '$plate — $actionLabel',
      'Detected at $cam ($confPct% confidence) · Gate: ${event['barrier_action'] ?? 'OPEN'}',
      const NotificationDetails(
        android: AndroidNotificationDetails(
          'resident_gate_alerts',
          'Vehicle Check-In / Check-Out Alerts',
          importance: Importance.high,
          priority: Priority.high,
          playSound: true,
        ),
      ),
    );
  }
}

class ResidentWsService {
  final ResidentApiService api;
  final _eventsController = StreamController<Map<String, dynamic>>.broadcast();
  WebSocketChannel? _channel;
  Timer? _reconnectTimer;
  Timer? _pingTimer;
  bool _running = false;

  ResidentWsService(this.api);

  Stream<Map<String, dynamic>> get events => _eventsController.stream;

  void start() {
    _running = true;
    _connect();
  }

  void stop() {
    _running = false;
    _reconnectTimer?.cancel();
    _pingTimer?.cancel();
    _channel?.sink.close();
    _channel = null;
  }

  void _connect() {
    if (!_running || !api.hasToken) return;
    _pingTimer?.cancel();
    try {
      _channel = WebSocketChannel.connect(Uri.parse(api.buildWebSocketUrl()));
      _pingTimer = Timer.periodic(const Duration(seconds: 20), (_) {
        try {
          _channel?.sink.add('ping');
        } catch (_) {}
      });
      _channel!.stream.listen(
        (raw) {
          try {
            final parsed = jsonDecode(raw.toString()) as Map<String, dynamic>;
            if (parsed['event'] != 'pong' && !_eventsController.isClosed) {
              _eventsController.add(parsed);
            }
          } catch (_) {}
        },
        onError: (_) => _scheduleReconnect(),
        onDone: () => _scheduleReconnect(),
      );
    } catch (_) {
      _scheduleReconnect();
    }
  }

  void _scheduleReconnect() {
    _pingTimer?.cancel();
    _channel = null;
    if (!_running) return;
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(const Duration(seconds: 3), _connect);
  }

  void dispose() {
    stop();
    _eventsController.close();
  }
}
