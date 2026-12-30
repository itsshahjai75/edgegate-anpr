import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import '../resident_toast.dart';

const _weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

DateTime? parseResidentUtc(String raw) {
  var s = raw.trim();
  if (s.isEmpty) return null;
  if (RegExp(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}').hasMatch(s) &&
      !RegExp(r'(Z|[+-]\d{2}:?\d{2})$', caseSensitive: false).hasMatch(s)) {
    s = '${s.replaceFirst(' ', 'T')}Z';
  }
  return DateTime.tryParse(s)?.toLocal();
}

String formatResidentDateTime(String? raw) {
  if (raw == null || raw.trim().isEmpty) return '—';
  final d = parseResidentUtc(raw);
  if (d == null) return raw;
  final dd = d.day.toString().padLeft(2, '0');
  final mm = d.month.toString().padLeft(2, '0');
  final yyyy = d.year.toString();
  final eee = _weekdays[(d.weekday - 1).clamp(0, 6)];
  final h12 = d.hour % 12 == 0 ? 12 : d.hour % 12;
  final hh = h12.toString().padLeft(2, '0');
  final mi = d.minute.toString().padLeft(2, '0');
  final ss = d.second.toString().padLeft(2, '0');
  final ampm = d.hour >= 12 ? 'PM' : 'AM';
  return '$dd-$mm-$yyyy $eee $hh:$mi:$ss $ampm';
}

class ResidentApiService {
  static const _keyServerUrl = 'resident_server_url';
  static const _keyLocalUrl = 'resident_local_url';
  static const _keyRemoteUrl = 'resident_remote_url';
  static const _keyToken = 'resident_jwt_token';
  static const _keyRememberFlag = 'res_remember_me';
  static const _keyRememberUser = 'res_remember_user';
  static const _keyRememberPass = 'res_remember_pass';

  String _serverUrl = 'http://192.168.1.10:18472';
  String _localUrl = 'http://192.168.1.10:18472';
  String _remoteUrl = '';
  String? _token;
  bool _rememberMe = false;
  String _savedUser = '';
  String _savedPass = '';

  String get serverUrl => _serverUrl;
  String get localUrl => _localUrl;
  String get remoteUrl => _remoteUrl;
  bool get hasToken => _token != null && _token!.isNotEmpty;
  bool get rememberMe => _rememberMe;
  String get savedUsername => _savedUser;
  String get savedPassword => _savedPass;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    _localUrl = prefs.getString(_keyLocalUrl) ?? _localUrl;
    _remoteUrl = prefs.getString(_keyRemoteUrl) ?? _remoteUrl;
    _serverUrl = _clean(prefs.getString(_keyServerUrl) ?? _localUrl);
    // Keep session token in memory only (exit/inactivity requires sign-in)
    await prefs.remove(_keyToken);
    _token = null;
    _rememberMe = prefs.getBool(_keyRememberFlag) ?? false;
    _savedUser = prefs.getString(_keyRememberUser) ?? '';
    final enc = prefs.getString(_keyRememberPass) ?? '';
    if (enc.isNotEmpty) {
      try {
        _savedPass = utf8.decode(base64Decode(enc));
      } catch (_) {
        _savedPass = '';
      }
    }
  }

  String _clean(String u) => u.trim().replaceAll(RegExp(r'/+$'), '');

  Future<void> setServerUrl(String url, {bool? isRemotePreset}) async {
    final cleaned = _clean(url);
    _serverUrl = cleaned;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyServerUrl, cleaned);
    if (isRemotePreset == true) {
      _remoteUrl = cleaned;
      await prefs.setString(_keyRemoteUrl, cleaned);
    } else if (isRemotePreset == false) {
      _localUrl = cleaned;
      await prefs.setString(_keyLocalUrl, cleaned);
    }
  }

  Future<void> saveRememberedCredentials(String username, String password, bool remember) async {
    final prefs = await SharedPreferences.getInstance();
    _rememberMe = remember;
    if (!remember) {
      _savedUser = '';
      _savedPass = '';
      await prefs.setBool(_keyRememberFlag, false);
      await prefs.remove(_keyRememberUser);
      await prefs.remove(_keyRememberPass);
      return;
    }
    _savedUser = username;
    _savedPass = password;
    await prefs.setBool(_keyRememberFlag, true);
    await prefs.setString(_keyRememberUser, username);
    await prefs.setString(_keyRememberPass, base64Encode(utf8.encode(password)));
  }

  Future<void> setToken(String? token) async {
    _token = token;
  }

  Future<String> autoResolveServerUrl() async {
    final candidates = <String>[
      _serverUrl,
      if (_localUrl.isNotEmpty && _localUrl != _serverUrl) _localUrl,
      if (_remoteUrl.isNotEmpty && _remoteUrl != _serverUrl) _remoteUrl,
    ];
    for (final c in candidates) {
      final cleaned = _clean(c);
      if (cleaned.isEmpty) continue;
      try {
        final resp = await http
            .get(Uri.parse('$cleaned/health'))
            .timeout(const Duration(seconds: 3));
        if (resp.statusCode == 200) {
          _serverUrl = cleaned;
          final prefs = await SharedPreferences.getInstance();
          await prefs.setString(_keyServerUrl, cleaned);
          return cleaned;
        }
      } catch (_) {}
    }
    throw Exception('Unable to reach Gate Server on Wi-Fi or Mobile Internet.');
  }

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        if (_token != null) 'Authorization': 'Bearer $_token',
      };

  String buildMediaUrl(String? path) {
    if (path == null || path.isEmpty) return '';
    if (path.startsWith('http://') || path.startsWith('https://')) return path;
    final sep = path.contains('?') ? '&' : '?';
    return '$_serverUrl$path${_token != null ? '${sep}token=$_token' : ''}';
  }

  String buildWebSocketUrl() {
    final uri = Uri.parse(_serverUrl);
    final wsScheme = uri.scheme == 'https' ? 'wss' : 'ws';
    final portPart = uri.hasPort ? ':${uri.port}' : '';
    return '$wsScheme://${uri.host}$portPart/ws/events?token=${Uri.encodeQueryComponent(_token ?? '')}';
  }

  Future<Map<String, dynamic>> login(String username, String password) async {
    return ResidentToast.track('Signing in...', 'Signed in successfully', () async {
      final resp = await http.post(
        Uri.parse('$_serverUrl/api/auth/login'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'username': username.trim(), 'password': password}),
      );
      if (resp.statusCode != 200) {
        final body = jsonDecode(resp.body);
        throw Exception(body['detail'] ?? 'Login failed (${resp.statusCode})');
      }
      final data = jsonDecode(resp.body) as Map<String, dynamic>;
      await setToken(data['access_token'] as String);
      return data;
    });
  }

  Future<String> forgotPassword(String identifier) async {
    return ResidentToast.track('Requesting authorization OTP...', 'OTP issued (valid 10 min)', () async {
      final resp = await http.post(
        Uri.parse('$_serverUrl/api/auth/forgot-password'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'username': identifier.trim()}),
      );
      final body = jsonDecode(resp.body) as Map<String, dynamic>;
      if (resp.statusCode != 200) {
        throw Exception(body['detail'] ?? 'Failed to request OTP');
      }
      return (body['message'] ?? 'OTP issued').toString();
    });
  }

  Future<String> resetPasswordWithOtp(String identifier, String otp, String newPassword) async {
    return ResidentToast.track('Verifying OTP & resetting password...', 'Password updated cleanly', () async {
      final resp = await http.post(
        Uri.parse('$_serverUrl/api/auth/reset-password'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'username': identifier.trim(),
          'otp': otp.trim(),
          'new_password': newPassword,
        }),
      );
      final body = jsonDecode(resp.body) as Map<String, dynamic>;
      if (resp.statusCode != 200) {
        throw Exception(body['detail'] ?? 'Failed to reset password');
      }
      return (body['message'] ?? 'Password updated').toString();
    });
  }

  Future<Map<String, dynamic>> getProfile() async {
    final resp = await http.get(Uri.parse('$_serverUrl/api/resident/me'), headers: _headers);
    if (resp.statusCode != 200) {
      throw Exception('Failed to load resident profile (${resp.statusCode})');
    }
    return jsonDecode(resp.body) as Map<String, dynamic>;
  }

  Future<List<Map<String, dynamic>>> getLogs({String? cameraType, String? plate}) async {
    final params = <String, String>{};
    if (cameraType != null && cameraType.isNotEmpty) params['camera_type'] = cameraType;
    if (plate != null && plate.isNotEmpty) params['plate'] = plate;
    final uri = Uri.parse('$_serverUrl/api/resident/logs').replace(queryParameters: params.isEmpty ? null : params);
    final resp = await http.get(uri, headers: _headers);
    if (resp.statusCode != 200) {
      throw Exception('Failed to load logs (${resp.statusCode})');
    }
    return (jsonDecode(resp.body) as List).cast<Map<String, dynamic>>();
  }
}
