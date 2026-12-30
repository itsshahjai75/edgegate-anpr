class SetupStatus {
  final bool needsSetup;
  final int userCount;

  SetupStatus({required this.needsSetup, required this.userCount});

  factory SetupStatus.fromJson(Map<String, dynamic> json) => SetupStatus(
        needsSetup: json['needs_setup'] == true,
        userCount: (json['user_count'] as num?)?.toInt() ?? 0,
      );
}

class UserProfile {
  final int id;
  final String username;
  final String role;
  final bool isActive;

  UserProfile({
    required this.id,
    required this.username,
    required this.role,
    required this.isActive,
  });

  factory UserProfile.fromJson(Map<String, dynamic> json) => UserProfile(
        id: (json['id'] as num).toInt(),
        username: json['username']?.toString() ?? '',
        role: json['role']?.toString() ?? 'admin',
        isActive: json['is_active'] != false,
      );
}

class AuthTokenResponse {
  final String accessToken;
  final UserProfile user;

  AuthTokenResponse({required this.accessToken, required this.user});

  factory AuthTokenResponse.fromJson(Map<String, dynamic> json) =>
      AuthTokenResponse(
        accessToken: json['access_token']?.toString() ?? '',
        user: UserProfile.fromJson(
          (json['user'] as Map<String, dynamic>?) ?? <String, dynamic>{},
        ),
      );
}

class VehicleModel {
  final int id;
  final String plateNumber;
  final String ownerName;
  final String? companyName;
  final String? vehicleType;
  final String? notes;
  final bool isActive;

  VehicleModel({
    required this.id,
    required this.plateNumber,
    required this.ownerName,
    this.companyName,
    this.vehicleType,
    this.notes,
    required this.isActive,
  });

  factory VehicleModel.fromJson(Map<String, dynamic> json) => VehicleModel(
        id: (json['id'] as num).toInt(),
        plateNumber: json['plate_number']?.toString() ?? '',
        ownerName: json['owner_name']?.toString() ?? '',
        companyName: json['company_name']?.toString(),
        vehicleType: json['vehicle_type']?.toString(),
        notes: json['notes']?.toString(),
        isActive: json['is_active'] != false,
      );
}

class CompanyLogoImageModel {
  final int id;
  final int companyId;
  final int slotIndex;
  final String? angleLabel;
  final String filename;
  final bool hasEmbedding;
  final String fileUrl;

  CompanyLogoImageModel({
    required this.id,
    required this.companyId,
    required this.slotIndex,
    this.angleLabel,
    required this.filename,
    required this.hasEmbedding,
    required this.fileUrl,
  });

  factory CompanyLogoImageModel.fromJson(Map<String, dynamic> json) =>
      CompanyLogoImageModel(
        id: (json['id'] as num).toInt(),
        companyId: (json['company_id'] as num).toInt(),
        slotIndex: (json['slot_index'] as num?)?.toInt() ?? 0,
        angleLabel: json['angle_label']?.toString(),
        filename: json['filename']?.toString() ?? '',
        hasEmbedding: json['has_embedding'] == true,
        fileUrl: json['file_url']?.toString() ?? '',
      );
}

class CompanyModel {
  final int id;
  final String name;
  final String? description;
  final bool isActive;
  final int imageCount;
  final List<CompanyLogoImageModel> images;

  CompanyModel({
    required this.id,
    required this.name,
    this.description,
    required this.isActive,
    required this.imageCount,
    required this.images,
  });

  factory CompanyModel.fromJson(Map<String, dynamic> json) {
    final rawImgs = (json['images'] as List<dynamic>?) ?? <dynamic>[];
    return CompanyModel(
      id: (json['id'] as num).toInt(),
      name: json['name']?.toString() ?? '',
      description: json['description']?.toString(),
      isActive: json['is_active'] != false,
      imageCount: (json['image_count'] as num?)?.toInt() ?? rawImgs.length,
      images: rawImgs
          .map((e) => CompanyLogoImageModel.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}

class RoiBoxModel {
  final double x;
  final double y;
  final double w;
  final double h;

  RoiBoxModel({
    required this.x,
    required this.y,
    required this.w,
    required this.h,
  });

  factory RoiBoxModel.fromJson(Map<String, dynamic> json) => RoiBoxModel(
        x: (json['x'] as num?)?.toDouble() ?? 0.1,
        y: (json['y'] as num?)?.toDouble() ?? 0.1,
        w: (json['w'] as num?)?.toDouble() ?? 0.6,
        h: (json['h'] as num?)?.toDouble() ?? 0.4,
      );

  Map<String, dynamic> toJson() => {'x': x, 'y': y, 'w': w, 'h': h};
}

class CameraModel {
  final int id;
  final String name;
  final String sourceUrl;
  final String gateName;
  final bool isActive;
  final RoiBoxModel plateRoi;
  final RoiBoxModel windshieldRoi;
  final double plateConfidenceThreshold;
  final double logoConfidenceThreshold;
  final int cooldownSeconds;
  final String barrierDriver;

  CameraModel({
    required this.id,
    required this.name,
    required this.sourceUrl,
    required this.gateName,
    required this.isActive,
    required this.plateRoi,
    required this.windshieldRoi,
    required this.plateConfidenceThreshold,
    required this.logoConfidenceThreshold,
    required this.cooldownSeconds,
    required this.barrierDriver,
  });

  factory CameraModel.fromJson(Map<String, dynamic> json) => CameraModel(
        id: (json['id'] as num).toInt(),
        name: json['name']?.toString() ?? '',
        sourceUrl: json['source_url']?.toString() ?? '',
        gateName: json['gate_name']?.toString() ?? 'Main Gate',
        isActive: json['is_active'] != false,
        plateRoi: RoiBoxModel.fromJson(
          (json['plate_roi'] as Map<String, dynamic>?) ?? <String, dynamic>{},
        ),
        windshieldRoi: RoiBoxModel.fromJson(
          (json['windshield_roi'] as Map<String, dynamic>?) ?? <String, dynamic>{},
        ),
        plateConfidenceThreshold:
            (json['plate_confidence_threshold'] as num?)?.toDouble() ?? 0.6,
        logoConfidenceThreshold:
            (json['logo_confidence_threshold'] as num?)?.toDouble() ?? 0.72,
        cooldownSeconds: (json['cooldown_seconds'] as num?)?.toInt() ?? 10,
        barrierDriver: json['barrier_driver']?.toString() ?? 'MOCK',
      );
}

class ScanEventModel {
  final int? id;
  final int? cameraId;
  final String cameraName;
  final String timestamp;
  final String scanStatus;
  final String matchType;
  final String? detectedText;
  final String? vehicleType;
  final String? vehicleBrand;
  final String? vehicleModel;
  final String? matchedCompany;
  final double confidence;
  final bool isVerified;
  final String? guardAction;
  final String barrierAction;
  final String? snapshotUrl;

  ScanEventModel({
    this.id,
    this.cameraId,
    required this.cameraName,
    required this.timestamp,
    required this.scanStatus,
    required this.matchType,
    this.detectedText,
    this.vehicleType,
    this.vehicleBrand,
    this.vehicleModel,
    this.matchedCompany,
    required this.confidence,
    this.isVerified = true,
    this.guardAction,
    required this.barrierAction,
    this.snapshotUrl,
  });

  factory ScanEventModel.fromJson(Map<String, dynamic> json) => ScanEventModel(
        id: ((json['id'] ?? json['scan_log_id']) as num?)?.toInt(),
        cameraId: (json['camera_id'] as num?)?.toInt(),
        cameraName: json['camera_name']?.toString() ?? 'Gate Camera',
        timestamp: json['timestamp']?.toString() ?? '',
        scanStatus: json['scan_status']?.toString() ?? 'DENIED',
        matchType: json['match_type']?.toString() ?? 'NONE',
        detectedText: json['detected_text']?.toString(),
        vehicleType: json['vehicle_type']?.toString(),
        vehicleBrand: json['vehicle_brand']?.toString(),
        vehicleModel: json['vehicle_model']?.toString(),
        matchedCompany: json['matched_company']?.toString(),
        confidence: (json['confidence'] as num?)?.toDouble() ?? 0.0,
        isVerified: json['is_verified'] != false,
        guardAction: json['guard_action']?.toString(),
        barrierAction:
            (json['barrier_action'] ?? json['barrier_status'])?.toString() ?? 'CLOSED',
        snapshotUrl: json['snapshot_url']?.toString(),
      );
}

class BarrierStateModel {
  final int cameraId;
  final String status;
  final String driver;
  final String? lastReason;

  BarrierStateModel({
    required this.cameraId,
    required this.status,
    required this.driver,
    this.lastReason,
  });

  factory BarrierStateModel.fromJson(Map<String, dynamic> json) =>
      BarrierStateModel(
        cameraId: (json['camera_id'] as num).toInt(),
        status: json['status']?.toString() ?? 'CLOSED',
        driver: json['driver']?.toString() ?? 'MOCK',
        lastReason: json['last_reason']?.toString(),
      );
}

class HealthModel {
  static const String mobileAppVersion = '2.1.10';
  final String status;
  final String version;
  final String buildDate;
  final bool walActive;
  final bool ocrReady;
  final double cpuPercent;
  final double memoryPercent;

  HealthModel({
    required this.status,
    this.version = mobileAppVersion,
    this.buildDate = '2026-12-20',
    required this.walActive,
    required this.ocrReady,
    required this.cpuPercent,
    required this.memoryPercent,
  });

  factory HealthModel.fromJson(Map<String, dynamic> json) => HealthModel(
        status: json['status']?.toString() ?? 'ok',
        version: json['version']?.toString() ?? mobileAppVersion,
        buildDate: json['build_date']?.toString() ?? '',
        walActive: json['wal_active'] == true,
        ocrReady: json['ocr_ready'] == true,
        cpuPercent: (json['cpu_percent'] as num?)?.toDouble() ?? 0.0,
        memoryPercent: (json['memory_percent'] as num?)?.toDouble() ?? 0.0,
      );
}

class SystemSettingsModel {
  final bool serviceEnabled;
  final String serviceDisabledReason;
  final String barrierMode;
  final bool simulationMode;
  final int defaultCooldownSeconds;
  final int cameraCheckIntervalMinutes;
  final String webhookUrl;
  final bool fcmEnabled;
  final String httpRelayUrl;
  final String usbRelayPort;

  SystemSettingsModel({
    this.serviceEnabled = true,
    this.serviceDisabledReason = '',
    required this.barrierMode,
    required this.simulationMode,
    required this.defaultCooldownSeconds,
    this.cameraCheckIntervalMinutes = 15,
    required this.webhookUrl,
    required this.fcmEnabled,
    required this.httpRelayUrl,
    required this.usbRelayPort,
  });

  factory SystemSettingsModel.fromJson(Map<String, dynamic> json) =>
      SystemSettingsModel(
        serviceEnabled: json['service_enabled'] != false,
        serviceDisabledReason: json['service_disabled_reason']?.toString() ?? '',
        barrierMode: json['barrier_mode']?.toString() ?? 'MOCK',
        simulationMode: json['simulation_mode'] != false,
        defaultCooldownSeconds:
            (json['default_cooldown_seconds'] as num?)?.toInt() ?? 10,
        cameraCheckIntervalMinutes:
            (json['camera_check_interval_minutes'] as num?)?.toInt() ?? 15,
        webhookUrl: json['webhook_url']?.toString() ?? '',
        fcmEnabled: json['fcm_enabled'] == true,
        httpRelayUrl: json['http_relay_url']?.toString() ?? '',
        usbRelayPort: json['usb_relay_port']?.toString() ?? '',
      );
}
