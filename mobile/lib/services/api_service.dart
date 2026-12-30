import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import '../models/anpr_models.dart';
import '../widgets/app_toast.dart';

const _weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

DateTime? parseUtcDateTime(String raw) {
  var s = raw.trim();
  if (s.isEmpty) return null;
  if (RegExp(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}').hasMatch(s) &&
      !RegExp(r'(Z|[+-]\d{2}:?\d{2})$', caseSensitive: false).hasMatch(s)) {
    s = '${s.replaceFirst(' ', 'T')}Z';
  }
  return DateTime.tryParse(s)?.toLocal();
}

String formatEdgeDateTime(String? raw) {
  if (raw == null || raw.trim().isEmpty) return '—';
  final d = parseUtcDateTime(raw);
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

class ApiException implements Exception {
  final int statusCode;
  final String message;
  ApiException(this.statusCode, this.message);

  @override
  String toString() => 'ApiException($statusCode): $message';
}

class ApiService {
  static const _deviceAuthChannel = MethodChannel('edgegate/device_auth');
  static const _shareChannel = MethodChannel('edgegate/share');
  static const _kServerUrlKey = 'anpr_server_url';
  static const _kLocalUrlKey = 'anpr_local_url';
  static const _kRemoteUrlKey = 'anpr_remote_url';
  static const _kTokenKey = 'anpr_jwt_token';
  static const _kRememberFlagKey = 'eg_remember_me';
  static const _kRememberUserKey = 'eg_remember_user';
  static const _kRememberPassKey = 'eg_remember_pass';
  static const _kQuickPinKey = 'eg_quick_pin';
  static const _kDeviceBioKey = 'eg_device_bio';

  String _serverUrl = 'http://192.168.1.100:18472';
  String _localUrl = 'http://192.168.1.100:18472';
  String _remoteUrl = 'https://gate.yourdomain.com';
  String _token = '';
  bool _rememberMe = false;
  String _savedUser = '';
  String _savedPass = '';
  String _quickPin = '';
  bool _deviceBioEnabled = false;

  String get serverUrl => _serverUrl;
  String get localUrl => _localUrl;
  String get remoteUrl => _remoteUrl;
  String get token => _token;
  bool get hasToken => _token.isNotEmpty;
  bool get rememberMe => _rememberMe;
  String get savedUsername => _savedUser;
  String get savedPassword => _savedPass;
  bool get hasQuickPin => _quickPin.isNotEmpty;
  bool get deviceBiometricEnabled => _deviceBioEnabled;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    _localUrl = prefs.getString(_kLocalUrlKey) ?? _localUrl;
    _remoteUrl = prefs.getString(_kRemoteUrlKey) ?? _remoteUrl;
    _serverUrl = _cleanUrl(prefs.getString(_kServerUrlKey) ?? _localUrl);
    // Active session token is kept in memory only (closing app requires sign-in / quick unlock)
    await prefs.remove(_kTokenKey);
    _token = '';
    _rememberMe = prefs.getBool(_kRememberFlagKey) ?? false;
    _savedUser = prefs.getString(_kRememberUserKey) ?? '';
    final encodedPass = prefs.getString(_kRememberPassKey) ?? '';
    if (encodedPass.isNotEmpty) {
      try {
        _savedPass = utf8.decode(base64Decode(encodedPass));
      } catch (_) {
        _savedPass = '';
      }
    }
    _quickPin = prefs.getString(_kQuickPinKey) ?? '';
    _deviceBioEnabled = prefs.getBool(_kDeviceBioKey) ?? false;
  }

  Future<void> saveRememberedCredentials(String username, String password, bool remember) async {
    final prefs = await SharedPreferences.getInstance();
    _rememberMe = remember;
    if (!remember) {
      _savedUser = '';
      _savedPass = '';
      await prefs.setBool(_kRememberFlagKey, false);
      await prefs.remove(_kRememberUserKey);
      await prefs.remove(_kRememberPassKey);
      return;
    }
    _savedUser = username;
    _savedPass = password;
    await prefs.setBool(_kRememberFlagKey, true);
    await prefs.setString(_kRememberUserKey, username);
    await prefs.setString(_kRememberPassKey, base64Encode(utf8.encode(password)));
  }

  Future<void> setQuickPin(String? pin) async {
    final prefs = await SharedPreferences.getInstance();
    final cleaned = (pin ?? '').trim();
    if (cleaned.isEmpty) {
      _quickPin = '';
      await prefs.remove(_kQuickPinKey);
    } else {
      _quickPin = cleaned;
      await prefs.setString(_kQuickPinKey, cleaned);
    }
  }

  bool verifyQuickPin(String pin) => _quickPin.isNotEmpty && _quickPin == pin.trim();

  Future<void> setDeviceBiometricEnabled(bool enabled) async {
    final prefs = await SharedPreferences.getInstance();
    _deviceBioEnabled = enabled;
    await prefs.setBool(_kDeviceBioKey, enabled);
  }

  Future<bool> canUseDeviceLock() async {
    try {
      final ok = await _deviceAuthChannel.invokeMethod<bool>('canAuthenticate');
      return ok == true;
    } catch (_) {
      return false;
    }
  }

  Future<bool> authenticateWithDeviceLock() async {
    try {
      final ok = await _deviceAuthChannel.invokeMethod<bool>('authenticate', {
        'title': 'EdgeGate Quick Unlock',
        'subtitle': 'Verify fingerprint, face, or device PIN to login',
      });
      return ok == true;
    } catch (_) {
      return false;
    }
  }

  Future<AuthTokenResponse> quickLoginWithSavedCredentials() async {
    if (_savedUser.isEmpty || _savedPass.isEmpty) {
      throw ApiException(400, 'Enable Remember Me and sign in once first to use quick unlock.');
    }
    return login(_savedUser, _savedPass);
  }

  /// Try active URL, then automatically fail over between Local Wi-Fi and Remote HTTPS Internet URL.
  Future<String> autoResolveServerUrl() async {
    final candidates = <String>[
      _serverUrl,
      if (_localUrl.isNotEmpty && _localUrl != _serverUrl) _localUrl,
      if (_remoteUrl.isNotEmpty && _remoteUrl != _serverUrl && !_remoteUrl.contains('yourdomain.com')) _remoteUrl,
    ];
    for (final candidate in candidates) {
      final cleaned = _cleanUrl(candidate);
      if (cleaned.isEmpty) continue;
      try {
        final res = await http
            .get(Uri.parse('$cleaned/health'), headers: _headers(jsonBody: false))
            .timeout(const Duration(seconds: 3));
        if (res.statusCode == 200) {
          _serverUrl = cleaned;
          final prefs = await SharedPreferences.getInstance();
          await prefs.setString(_kServerUrlKey, cleaned);
          return cleaned;
        }
      } catch (_) {}
    }
    throw ApiException(503, 'Cannot reach Local Wi-Fi or Remote HTTPS server.');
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
    return AppToast.track('Creating Admin account...', 'Admin setup complete', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/auth/setup'),
        headers: _headers(),
        body: jsonEncode({'username': username, 'password': password}),
      );
      final data = AuthTokenResponse.fromJson(_decodeResponse(res) as Map<String, dynamic>);
      await setToken(data.accessToken);
      return data;
    });
  }

  Future<AuthTokenResponse> login(String username, String password) async {
    return AppToast.track('Signing in...', 'Signed in', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/auth/login'),
        headers: _headers(),
        body: jsonEncode({'username': username, 'password': password}),
      );
      final data = AuthTokenResponse.fromJson(_decodeResponse(res) as Map<String, dynamic>);
      await setToken(data.accessToken);
      return data;
    });
  }

  Future<UserProfile> getMe() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/auth/me'),
      headers: _headers(jsonBody: false),
    );
    return UserProfile.fromJson(_decodeResponse(res) as Map<String, dynamic>);
  }

  Future<void> changePassword(String currentPassword, String newPassword) async {
    return AppToast.track('Updating password...', 'Password updated successfully', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/auth/change-password'),
        headers: _headers(),
        body: jsonEncode({
          'current_password': currentPassword,
          'new_password': newPassword,
        }),
      );
      _decodeResponse(res);
    });
  }

  Future<String> forgotPassword(String username) async {
    return AppToast.track('Requesting authorization OTP...', 'OTP issued (valid 10 min)', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/auth/forgot-password'),
        headers: _headers(),
        body: jsonEncode({'username': username.trim()}),
      );
      final map = _decodeResponse(res) as Map<String, dynamic>;
      return (map['message'] ?? 'OTP issued').toString();
    });
  }

  Future<String> resetPasswordWithOtp(String username, String otp, String newPassword) async {
    return AppToast.track('Verifying OTP & resetting password...', 'Password reset successfully', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/auth/reset-password'),
        headers: _headers(),
        body: jsonEncode({
          'username': username.trim(),
          'otp': otp.trim(),
          'new_password': newPassword,
        }),
      );
      final map = _decodeResponse(res) as Map<String, dynamic>;
      return (map['message'] ?? 'Password reset').toString();
    });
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
    return AppToast.track('Saving vehicle...', 'Vehicle added', () async {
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
    });
  }

  Future<void> updateVehicle(int id, Map<String, dynamic> updates) async {
    return AppToast.track('Updating vehicle...', 'Vehicle updated', () async {
      final res = await http.put(
        Uri.parse('$_serverUrl/api/vehicles/$id'),
        headers: _headers(),
        body: jsonEncode(updates),
      );
      _decodeResponse(res);
    });
  }

  Future<void> toggleVehicle(int id) async {
    return AppToast.track('Updating vehicle status...', 'Vehicle status updated', () async {
      final res = await http.patch(
        Uri.parse('$_serverUrl/api/vehicles/$id/toggle'),
        headers: _headers(jsonBody: false),
      );
      _decodeResponse(res);
    });
  }

  Future<void> deleteVehicle(int id) async {
    return AppToast.track('Deleting vehicle...', 'Vehicle deleted', () async {
      final res = await http.delete(
        Uri.parse('$_serverUrl/api/vehicles/$id'),
        headers: _headers(jsonBody: false),
      );
      _decodeResponse(res);
    });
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
    return AppToast.track('Saving company...', 'Company created', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/companies'),
        headers: _headers(),
        body: jsonEncode({'name': name, 'description': description}),
      );
      _decodeResponse(res);
    });
  }

  Future<void> uploadCompanyLogo(int companyId, String filePath, {String? angleLabel}) async {
    return AppToast.track('Uploading logo image...', 'Logo uploaded', () async {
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
    });
  }

  Future<void> deleteCompanyLogoImage(int companyId, int imageId) async {
    return AppToast.track('Deleting logo image...', 'Logo deleted', () async {
      final res = await http.delete(
        Uri.parse('$_serverUrl/api/companies/$companyId/images/$imageId'),
        headers: _headers(jsonBody: false),
      );
      _decodeResponse(res);
    });
  }

  Future<void> deleteCompany(int companyId) async {
    return AppToast.track('Deleting company...', 'Company deleted', () async {
      final res = await http.delete(
        Uri.parse('$_serverUrl/api/companies/$companyId'),
        headers: _headers(jsonBody: false),
      );
      _decodeResponse(res);
    });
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
    return AppToast.track('Adding camera...', 'Camera added', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/cameras'),
        headers: _headers(),
        body: jsonEncode(payload),
      );
      _decodeResponse(res);
    });
  }

  Future<void> updateCamera(int id, Map<String, dynamic> payload) async {
    return AppToast.track('Updating camera...', 'Camera updated', () async {
      final res = await http.put(
        Uri.parse('$_serverUrl/api/cameras/$id'),
        headers: _headers(),
        body: jsonEncode(payload),
      );
      _decodeResponse(res);
    });
  }

  Future<void> updateCameraRoi(
    int id, {
    required RoiBoxModel plateRoi,
    required RoiBoxModel windshieldRoi,
  }) async {
    return AppToast.track('Saving ROI boundaries...', 'ROI saved', () async {
      final res = await http.patch(
        Uri.parse('$_serverUrl/api/cameras/$id/roi'),
        headers: _headers(),
        body: jsonEncode({
          'plate_roi': plateRoi.toJson(),
          'windshield_roi': windshieldRoi.toJson(),
        }),
      );
      _decodeResponse(res);
    });
  }

  Future<Map<String, dynamic>> testCamera(int id) async {
    return AppToast.track('Testing camera stream...', 'Camera test completed', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/cameras/$id/test'),
        headers: _headers(jsonBody: false),
      );
      final map = _decodeResponse(res) as Map<String, dynamic>;
      if (map['connected'] == false) {
        throw ApiException(502, (map['error'] ?? 'Camera stream unreachable').toString());
      }
      return map;
    });
  }

  Future<CameraModel> toggleCamera(int id) async {
    return AppToast.track('Updating camera status...', 'Camera status updated', () async {
      final res = await http.patch(
        Uri.parse('$_serverUrl/api/cameras/$id/toggle'),
        headers: _headers(jsonBody: false),
      );
      return CameraModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
    });
  }

  Future<Map<String, dynamic>> checkAllCameras() async {
    return AppToast.track('Checking all cameras...', 'Camera check finished', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/cameras/check-all'),
        headers: _headers(jsonBody: false),
      );
      return _decodeResponse(res) as Map<String, dynamic>;
    });
  }

  Future<Map<String, dynamic>> toggleService({bool? enabled, String? action, String reason = ''}) async {
    return AppToast.track('Updating EdgeGate service...', 'Service state updated', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/system/service/toggle'),
        headers: _headers(),
        body: jsonEncode({
          if (action != null) 'action': action,
          if (enabled != null) 'enabled': enabled,
          'reason': reason,
        }),
      );
      return _decodeResponse(res) as Map<String, dynamic>;
    });
  }

  Future<Map<String, dynamic>> getRuntimeStatus() async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/system/runtime'),
      headers: _headers(jsonBody: false),
    );
    return _decodeResponse(res) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> restartService() async {
    return AppToast.track('Restarting EdgeGate & clearing cache...', 'Fresh restart triggered', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/system/restart'),
        headers: _headers(jsonBody: false),
      );
      return _decodeResponse(res) as Map<String, dynamic>;
    });
  }

  Future<Map<String, dynamic>> clearSystemCaches() async {
    return AppToast.track('Clearing runtime caches...', 'Caches cleared', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/system/cache/clear'),
        headers: _headers(jsonBody: false),
      );
      return _decodeResponse(res) as Map<String, dynamic>;
    });
  }

  Future<void> deleteCamera(int id) async {
    return AppToast.track('Deleting camera...', 'Camera deleted', () async {
      final res = await http.delete(
        Uri.parse('$_serverUrl/api/cameras/$id'),
        headers: _headers(jsonBody: false),
      );
      _decodeResponse(res);
    });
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
    return AppToast.track(
      'Sending barrier ${action.toUpperCase()}...',
      'Barrier ${action.toUpperCase()} executed',
      () async {
        final res = await http.post(
          Uri.parse('$_serverUrl/api/barrier/$cameraId/$action'),
          headers: _headers(),
          body: jsonEncode({'auto_close': true}),
        );
        final map = _decodeResponse(res);
        if (map is Map<String, dynamic> && map['status'] == 'ERROR') {
          throw ApiException(502, (map['error'] ?? 'Barrier relay failed').toString());
        }
      },
    );
  }

  Future<List<ScanEventModel>> listScans({int limit = 30}) async {
    final res = await http.get(
      Uri.parse('$_serverUrl/api/scans?limit=$limit'),
      headers: _headers(jsonBody: false),
    );
    final list = _decodeResponse(res) as List<dynamic>;
    return list.map((e) => ScanEventModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<ScanEventModel> confirmScan(int scanId) async {
    return AppToast.track('Approving & opening barrier...', 'Entry approved', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/scans/$scanId/confirm'),
        headers: _headers(jsonBody: false),
      );
      return ScanEventModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
    });
  }

  Future<ScanEventModel> rejectScan(int scanId) async {
    return AppToast.track('Rejecting vehicle entry...', 'Entry rejected', () async {
      final res = await http.post(
        Uri.parse('$_serverUrl/api/scans/$scanId/reject'),
        headers: _headers(jsonBody: false),
      );
      return ScanEventModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
    });
  }

  Future<Map<String, dynamic>> getAnalysisReport({
    String? status,
    String? dateFrom,
    String? dateTo,
    String? search,
    int limit = 200,
  }) async {
    final params = <String, String>{'limit': '$limit', 'sort': 'recent'};
    if (status != null && status.isNotEmpty) params['status'] = status;
    if (dateFrom != null && dateFrom.isNotEmpty) params['date_from'] = dateFrom;
    if (dateTo != null && dateTo.isNotEmpty) params['date_to'] = dateTo;
    if (search != null && search.trim().isNotEmpty) params['search'] = search.trim();
    final uri = Uri.parse('$_serverUrl/api/analysis/logs').replace(queryParameters: params);
    final res = await http.get(uri, headers: _headers(jsonBody: false));
    return _decodeResponse(res) as Map<String, dynamic>;
  }

  Future<Uint8List> downloadReportBytes(
    String kind, {
    String? status,
    String? dateFrom,
    String? dateTo,
    String? search,
  }) async {
    final params = <String, String>{'sort': 'recent'};
    if (status != null && status.isNotEmpty) params['status'] = status;
    if (dateFrom != null && dateFrom.isNotEmpty) params['date_from'] = dateFrom;
    if (dateTo != null && dateTo.isNotEmpty) params['date_to'] = dateTo;
    if (search != null && search.trim().isNotEmpty) params['search'] = search.trim();
    final uri = Uri.parse('$_serverUrl/api/analysis/export/$kind').replace(queryParameters: params);
    final res = await http
        .get(uri, headers: _headers(jsonBody: false))
        .timeout(const Duration(seconds: 45));
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw ApiException(res.statusCode, 'Report export failed (${res.statusCode})');
    }
    return res.bodyBytes;
  }

  Future<String> saveReportToDownloads(String filename, String mimeType, Uint8List bytes) async {
    return AppToast.track('Saving report to Downloads...', 'Saved to Downloads', () async {
      final saved = await _shareChannel.invokeMethod<String>('saveToDownloads', {
        'filename': filename,
        'mimeType': mimeType,
        'bytes': bytes,
      });
      return saved ?? filename;
    });
  }

  Future<void> shareReportFile(
    String filename,
    String mimeType,
    Uint8List bytes, {
    String text = '',
    bool whatsappOnly = false,
  }) async {
    return AppToast.track('Preparing report to share...', 'Share sheet opened', () async {
      await _shareChannel.invokeMethod('shareFile', {
        'filename': filename,
        'mimeType': mimeType,
        'bytes': bytes,
        'text': text,
        'whatsappOnly': whatsappOnly,
      });
    });
  }

  Future<void> shareReportText(String text, {bool whatsappOnly = false}) async {
    return AppToast.track('Opening share sheet...', 'Summary ready to share', () async {
      await _shareChannel.invokeMethod('shareText', {
        'text': text,
        'whatsappOnly': whatsappOnly,
      });
    });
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
    return AppToast.track('Saving settings...', 'Settings updated', () async {
      final res = await http.put(
        Uri.parse('$_serverUrl/api/settings'),
        headers: _headers(),
        body: jsonEncode(updates),
      );
      return SystemSettingsModel.fromJson(_decodeResponse(res) as Map<String, dynamic>);
    });
  }
}
