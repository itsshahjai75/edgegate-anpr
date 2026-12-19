import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

class ResidentApiService {
  static const _keyServerUrl = 'resident_server_url';
  static const _keyToken = 'resident_jwt_token';

  String _serverUrl = 'http://192.168.1.10:18472';
  String? _token;

  String get serverUrl => _serverUrl;
  bool get hasToken => _token != null && _token!.isNotEmpty;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    _serverUrl = prefs.getString(_keyServerUrl) ?? _serverUrl;
    _token = prefs.getString(_keyToken);
  }

  Future<void> setServerUrl(String url) async {
    _serverUrl = url.trim().replaceAll(RegExp(r'/+$'), '');
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyServerUrl, _serverUrl);
  }

  Future<void> setToken(String? token) async {
    _token = token;
    final prefs = await SharedPreferences.getInstance();
    if (token == null) {
      await prefs.remove(_keyToken);
    } else {
      await prefs.setString(_keyToken, token);
    }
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
