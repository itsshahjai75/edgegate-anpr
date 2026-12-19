import 'dart:async';
import 'dart:convert';
import 'package:web_socket_channel/web_socket_channel.dart';
import 'api_service.dart';

class WsService {
  final ApiService api;
  final _eventsController = StreamController<Map<String, dynamic>>.broadcast();
  final _connectionController = StreamController<bool>.broadcast();

  WebSocketChannel? _channel;
  Timer? _reconnectTimer;
  Timer? _pingTimer;
  bool _running = false;
  bool _isConnected = false;

  WsService(this.api);

  Stream<Map<String, dynamic>> get events => _eventsController.stream;
  Stream<bool> get connectionState => _connectionController.stream;
  bool get isConnected => _isConnected;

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
    _setConnected(false);
  }

  void _setConnected(bool val) {
    _isConnected = val;
    if (!_connectionController.isClosed) {
      _connectionController.add(val);
    }
  }

  void _connect() {
    if (!_running || !api.hasToken) return;
    _pingTimer?.cancel();
    try {
      final wsUrl = api.buildWebSocketUrl();
      _channel = WebSocketChannel.connect(Uri.parse(wsUrl));
      _setConnected(true);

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
    _setConnected(false);
    _pingTimer?.cancel();
    _channel = null;
    if (!_running) return;
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(const Duration(seconds: 3), _connect);
  }

  void dispose() {
    stop();
    _eventsController.close();
    _connectionController.close();
  }
}
