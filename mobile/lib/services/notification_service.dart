import 'dart:typed_data';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import '../models/anpr_models.dart';

/// Optional Firebase Cloud Messaging hook for internet push relays.
/// Bind your FCM token registration callback when Firebase is configured.
typedef FcmTokenCallback = Future<void> Function(String token);

class NotificationService {
  final FlutterLocalNotificationsPlugin _plugin =
      FlutterLocalNotificationsPlugin();
  bool _initialized = false;
  int _notifIdCounter = 100;

  static const _authChannelId = 'edgegate_authorized';
  static const _deniedChannelId = 'edgegate_denied_alarm';

  Future<void> init() async {
    if (_initialized) return;
    const androidInit = AndroidInitializationSettings('@mipmap/ic_launcher');
    const settings = InitializationSettings(android: androidInit);
    await _plugin.initialize(settings);

    final androidPlugin = _plugin.resolvePlatformSpecificImplementation<
        AndroidFlutterLocalNotificationsPlugin>();
    await androidPlugin?.requestNotificationsPermission();

    await androidPlugin?.createNotificationChannel(
      const AndroidNotificationChannel(
        _authChannelId,
        'Authorized Gate Entries',
        description: 'Notifications when an authorized plate or logo opens the barrier',
        importance: Importance.defaultImportance,
        playSound: true,
      ),
    );

    await androidPlugin?.createNotificationChannel(
      AndroidNotificationChannel(
        _deniedChannelId,
        'Denied Access Alarms',
        description: 'High-priority alarm when an unrecognized vehicle is denied',
        importance: Importance.max,
        playSound: true,
        enableVibration: true,
        vibrationPattern: Int64List.fromList([0, 400, 150, 400, 150, 600]),
      ),
    );

    _initialized = true;
  }

  Future<void> showScanNotification(ScanEventModel scan) async {
    if (!_initialized) return;
    final isAlert = !scan.isVerified ||
        scan.scanStatus == 'DENIED' ||
        scan.scanStatus == 'PENDING_GUARD_CONFIRM' ||
        scan.scanStatus == 'REVERSE_UNVERIFIED';
    final title = scan.scanStatus == 'PENDING_GUARD_CONFIRM'
        ? 'GUARD CONFIRM REQUIRED — ${scan.cameraName}'
        : (scan.scanStatus == 'REVERSE_UNVERIFIED'
            ? 'REVERSE UNVERIFIED — ${scan.cameraName}'
            : (isAlert
                ? 'UNVERIFIED ALERT — ${scan.cameraName}'
                : 'BARRIER OPENED — ${scan.cameraName}'));
    final target = scan.detectedText ?? scan.matchedCompany ?? 'Unknown Vehicle';
    final confPct = (scan.confidence * 100).round();
    final body = isAlert
        ? '$target (${scan.scanStatus}, $confPct%). Check gate & confirm.'
        : '$target authorized via ${scan.matchType} ($confPct%).';

    final details = NotificationDetails(
      android: AndroidNotificationDetails(
        isAlert ? _deniedChannelId : _authChannelId,
        isAlert ? 'Denied Access Alarms' : 'Authorized Gate Entries',
        importance: isAlert ? Importance.max : Importance.defaultImportance,
        priority: isAlert ? Priority.max : Priority.defaultPriority,
        playSound: true,
        enableVibration: true,
        vibrationPattern: isAlert
            ? Int64List.fromList([0, 400, 150, 400, 150, 600])
            : Int64List.fromList([0, 180]),
      ),
    );

    _notifIdCounter += 1;
    await _plugin.show(_notifIdCounter, title, body, details);
  }

  /// Optional FCM hook for remote internet alerts when configured.
  Future<void> registerOptionalFcmHook(FcmTokenCallback? onTokenReady) async {
    if (onTokenReady == null) return;
    // Plug firebase_messaging getToken() here once google-services.json is added.
  }
}
