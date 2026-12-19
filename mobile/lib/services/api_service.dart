import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import '../models/anpr_models.dart';

class ApiException implements Exception {
  final int statusCode;
  final String message;
  ApiException(this.statusCode, this.message);

  @override
  String toString() => 'ApiException($statusCode): $message';
}

class ApiService {
  static const _kServerUrlKey = 'anpr_server_url';
  static const _kLocalUrlKey = 'anpr_local_url';
  static const _kRemoteUrlKey = 'anpr_remote_url';
  static const _kTokenKey = 'anpr_jwt_token';

  String _serverUrl = 'http://192.168.1.100:18472';
  String _localUrl = 'http://192.168.1.100:18472';
  String _remoteUrl = 'https://gate.yourdomain.com';
  String _token = '';

  String get serverUrl => _serverUrl;
  String get localUrl => _localUrl;
  String get remoteUrl => _remoteUrl;
  String get token => _token;
  bool get hasToken => _token.isNotEmpty;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    _localUrl = prefs.getString(_kLocalUrlKey) ?? _localUrl;
    _remoteUrl = prefs.getString(_kRemoteUrlKey) ?? _remoteUrl;
    _serverUrl = _cleanUrl(prefs.getString(_kServerUrlKey) ?? _localUrl);
    _token = prefs.getString(_kTokenKey) ?? '';
  }

  String _cleanUrl(String url) => url.trim().replaceAll(RegExp(r'/+$'), '');

  Future<void> setServerUrl(String url, {bool? isRemotePreset}) async {
    final cleaned = _cleanUrl(url);
    _serverUrl = cleaned;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kServerUrlKey, cleaned);
    if (isRemotePreset == true) {
      _remoteUrl = cleaned;
      await prefs.setString(_kRemoteUrlKey, cleaned);
    } else if (isRemotePreset == false) {
      _localUrl = cleaned;
      await prefs.setString(_kLocalUrlKey, cleaned);
    }
  }

  Future<void> setToken(String token) async {
    _token = token;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kTokenKey, token);
  }

  Future<void> clearToken() async {
    _token = '';
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_kTokenKey);
  }

  String buildMediaUrl(String path) {
    if (path.isEmpty) return '';
    final sep = path.contains('?') ? '&' : '?';
    return '$_serverUrl$path${_token.isNotEmpty ? '${sep}token=${Uri.encodeComponent(_token)}' : ''}';
  }

  String buildWebSocketUrl() {
    final uri = Uri.parse(_serverUrl);
    final wsScheme = uri.scheme == 'https' ? 'wss' : 'ws';
    final portPart = uri.hasPort ? ':${uri.port}' : '';
    return '$wsScheme://${uri.host}$portPart/ws/events?token=${Uri.encodeComponent(_token)}';
  }

  Map<String, String> _headers({bool jsonBody = true}) {
    final map = <String, String>{};
    if (jsonBody) map['Content-Type'] = 'application/json';
    if (_token.isNotEmpty) map['Authorization'] = 'Bearer $_token';
    return map;
  }

  dynamic _decodeResponse(http.Response res) {
    final body = res.body.isNotEmpty ? jsonDecode(res.body) : null;
    if (res.statusCode >= 200 && res.statusCode < 300) {
      return body;
    }
    final detail = (body is Map<String, dynamic> && body['detail'] != null)
        ? body['detail'].toString()
        : 'Request failed (${res.statusCode})';
    throw ApiException(res.statusCode, detail);
  }

  // --- Health & Auth ---

  Future<HealthModel> getHealth() async {
    final res = await http
        .get(Uri.parse('$_serverUrl/health'), headers: _headers(jsonBody: false))
        .timeout(const Duration(seconds: 6));
    return HealthModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }

  Future<SetupStatus> getSetupStatus() async {
    final res = await http
        .get(Uri.parse('$_serverUrl/api/auth/setup-status'))
        .timeout(const Duration(seconds: 6));
    return SetupStatus.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }

  Future<AuthTokenResponse> setupAdmin(String username, String password) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/auth/setup'),
      headers: _headers(),
      body: jsonEncode({'username': username, 'password': password}),
    );
    final data = AuthTokenResponse.fromJson(_decodeResponse(res) as Map<String, dynamic>);
    await setToken(data.accessToken);
    return data;
  }

  Future<AuthTokenResponse> login(String username, String password) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/auth/login'),
      headers: _headers(),
      body: jsonEncode({'username': username, 'password': password}),
    );
    final data = AuthTokenResponse.fromJson(_decodeResponse(res) as Map<String, dynamic>);
    await setToken(data.accessToken);
    return data;
  }

  Future<UserProfile> getMe() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/auth/me'),
      headers: _headers(jsonBody: false),
    );
    return UserProfile.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }

  Future<void> changePassword(String currentPassword, String newPassword) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/auth/change-password'),
      headers: _headers(),
      body: jsonEncode({
        'current_password': currentPassword,
        'new_password': newPassword,
      }),
    );
    _decodeResponse(res);
  }

  // --- Vehicles CRUD ---

  Future<List<VehicleModel>> listVehicles({String search = ''}) async {
    final uri = Uri.parse('$_serverUrl/api/vehicles').replace(
      queryParameters: search.isNotEmpty ? {'search': search} : null,
    );
    final res = await http.get(uri, headers: _headers(jsonBody: false));
    final list = _decodeResponse(res) as List<dynamic>;
    return list.map((e) => VehicleModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<void> createVehicle({
    required String plateNumber,
    required String ownerName,
    String? companyName,
    String vehicleType = 'Car',
  }) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/vehicles'),
      headers: _headers(),
      body: jsonEncode({
        'plate_number': plateNumber,
        'owner_name': ownerName,
        'company_name': companyName,
        'vehicle_type': vehicleType,
      }),
    );
    _decodeResponse(res);
  }

  Future<void> updateVehicle(int id, Map<String, dynamic> updates) async {
    final res = await http.put(
      Uri.parse('$_serverUrl/api/vehicles/$id'),
      headers: _headers(),
      body: jsonEncode(updates),
    );
    _decodeResponse(res);
  }

  Future<void> toggleVehicle(int id) async {
    final res = await http.patch(
      Uri.parse('$_serverUrl/api/vehicles/$id/toggle'),
      headers: _headers(jsonBody: false),
    );
    _decodeResponse(res);
  }

  Future<void> deleteVehicle(int id) async {
    final res = await http.delete(
      Uri.parse('$_serverUrl/api/vehicles/$id'),
      headers: _headers(jsonBody: false),
    );
    _decodeResponse(res);
  }

  // --- Companies & 5-Angle Logos ---

  Future<List<CompanyModel>> listCompanies() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/companies'),
      headers: _headers(jsonBody: false),
    );
    final list = _decodeResponse(res) as List<dynamic>;
    return list.map((e) => CompanyModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<void> createCompany(String name, String description) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/companies'),
      headers: _headers(),
      body: jsonEncode({'name': name, 'description': description}),
    );
    _decodeResponse(res);
  }

  Future<void> uploadCompanyLogo(int companyId, String filePath, {String? angleLabel}) async {
    final req = http.MultipartRequest(
      'POST',
      Uri.parse('$_serverUrl/api/companies/$companyId/images'),
    );
    req.headers['Authorization'] = 'Bearer $_token';
    if (angleLabel != null && angleLabel.isNotEmpty) {
      req.fields['angle_label'] = angleLabel;
    }
    req.files.add(await http.MultipartFile.fromPath('files', filePath));
    final streamed = await req.send();
    final res = await http.Response.fromStream(streamed);
    _decodeResponse(res);
  }

  Future<void> deleteCompanyLogoImage(int companyId, int imageId) async {
    final res = await http.delete(
      Uri.parse('$_serverUrl/api/companies/$companyId/images/$imageId'),
      headers: _headers(jsonBody: false),
    );
    _decodeResponse(res);
  }

  Future<void> deleteCompany(int companyId) async {
    final res = await http.delete(
      Uri.parse('$_serverUrl/api/companies/$companyId'),
      headers: _headers(jsonBody: false),
    );
    _decodeResponse(res);
  }

  // --- Cameras, ROIs & Barrier ---

  Future<List<CameraModel>> listCameras() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/cameras'),
      headers: _headers(jsonBody: false),
    );
    final list = _decodeResponse(res) as List<dynamic>;
    return list.map((e) => CameraModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<void> createCamera(Map<String, dynamic> payload) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/cameras'),
      headers: _headers(),
      body: jsonEncode(payload),
    );
    _decodeResponse(res);
  }

  Future<void> updateCamera(int id, Map<String, dynamic> payload) async {
    final res = await http.put(
      Uri.parse('$_serverUrl/api/cameras/$id'),
      headers: _headers(),
      body: jsonEncode(payload),
    );
    _decodeResponse(res);
  }

  Future<void> updateCameraRoi(
    int id, {
    required RoiBoxModel plateRoi,
    required RoiBoxModel windshieldRoi,
  }) async {
    final res = await http.patch(
      Uri.parse('$_serverUrl/api/cameras/$id/roi'),
      headers: _headers(),
      body: jsonEncode({
        'plate_roi': plateRoi.toJson(),
        'windshield_roi': windshieldRoi.toJson(),
      }),
    );
    _decodeResponse(res);
  }

  Future<Map<String, dynamic>> testCamera(int id) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/cameras/$id/test'),
      headers: _headers(jsonBody: false),
    );
    return _decodeResponse(res) as Map<String, dynamic>;
  }

  Future<CameraModel> toggleCamera(int id) async {
    final res = await http.patch(
      Uri.parse('$_serverUrl/api/cameras/$id/toggle'),
      headers: _headers(jsonBody: false),
    );
    return CameraModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }

  Future<Map<String, dynamic>> checkAllCameras() async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/cameras/check-all'),
      headers: _headers(jsonBody: false),
    );
    return _decodeResponse(res) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> toggleService({bool? enabled, String reason = ''}) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/system/service/toggle'),
      headers: _headers(),
      body: jsonEncode({
        if (enabled != null) 'enabled': enabled,
        'reason': reason,
      }),
    );
    return _decodeResponse(res) as Map<String, dynamic>;
  }

  Future<void> deleteCamera(int id) async {
    final res = await http.delete(
      Uri.parse('$_serverUrl/api/cameras/$id'),
      headers: _headers(jsonBody: false),
    );
    _decodeResponse(res);
  }

  Future<List<BarrierStateModel>> getBarrierStatuses() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/barrier/status'),
      headers: _headers(jsonBody: false),
    );
    final list = _decodeResponse(res) as List<dynamic>;
    return list.map((e) => BarrierStateModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<void> triggerBarrier(int cameraId, String action) async {
    final res = await http.post(
      Uri.parse('$_serverUrl/api/barrier/$cameraId/$action'),
      headers: _headers(),
      body: jsonEncode({'auto_close': true}),
    );
    _decodeResponse(res);
  }

  Future<List<ScanEventModel>> listScans({int limit = 30}) async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/scans?limit=$limit'),
      headers: _headers(jsonBody: false),
    );
    final list = _decodeResponse(res) as List<dynamic>;
    return list.map((e) => ScanEventModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  // --- Settings ---

  Future<SystemSettingsModel> getSettings() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/settings'),
      headers: _headers(jsonBody: false),
    );
    return SystemSettingsModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }

  Future<SystemSettingsModel> updateSettings(Map<String, dynamic> updates) async {
    final res = await http.put(
      Uri.parse('$_serverUrl/api/settings'),
      headers: _headers(),
      body: jsonEncode(updates),
    );
    return SystemSettingsModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }
}
