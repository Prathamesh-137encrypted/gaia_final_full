import 'account.dart';
import 'json_utils.dart';

class AdminOverview {
  const AdminOverview({this.activeUsers = 0, this.pendingRequests = 0, this.roversOnline = 0});
  final int activeUsers;
  final int pendingRequests;
  final int roversOnline;

  factory AdminOverview.fromJson(Map<String, dynamic> j) => AdminOverview(
        activeUsers: asInt(j['active_users']),
        pendingRequests: asInt(j['pending_requests']),
        roversOnline: asInt(j['rovers_online']),
      );
}

class AdminRequest {
  const AdminRequest({
    required this.id,
    required this.name,
    required this.phone,
    required this.purpose,
    required this.status,
    this.language = 'en',
    this.createdAt,
    this.sentAt,
    this.expiresAt,
  });
  final String id;
  final String name;
  final String phone;
  final String purpose; // signup | reset
  final RequestStatus status;
  final String language;
  final DateTime? createdAt;
  final DateTime? sentAt;
  final DateTime? expiresAt;

  bool get isReset => purpose == 'reset';

  factory AdminRequest.fromJson(Map<String, dynamic> j) => AdminRequest(
        id: asString(j['id']),
        name: asString(j['name']),
        phone: asString(j['phone']),
        purpose: asString(j['purpose'], 'signup'),
        status: parseRequestStatus(j['status']),
        language: asString(j['language'], 'en'),
        createdAt: asDate(j['created_at']),
        sentAt: asDate(j['sent_at']),
        expiresAt: asDate(j['expires_at']),
      );
}

/// Result of `send-otp`: the OTP is shown to the admin only to be placed in the SMS body.
class OtpIssue {
  const OtpIssue({
    required this.otp,
    required this.message,
    required this.phone,
    this.expiresAt,
  });
  final String otp;
  final String message;
  final String phone;
  final DateTime? expiresAt;

  factory OtpIssue.fromJson(Map<String, dynamic> j) => OtpIssue(
        otp: asString(j['otp']),
        message: asString(j['message']),
        phone: asString(j['phone']),
        expiresAt: asDate(j['expires_at']),
      );
}

class AdminUser {
  const AdminUser({
    required this.id,
    required this.name,
    required this.username,
    required this.phone,
    required this.status,
    this.createdAt,
  });
  final String id;
  final String name;
  final String username;
  final String phone;
  final String status;
  final DateTime? createdAt;

  bool get isActive => status == 'active';

  factory AdminUser.fromJson(Map<String, dynamic> j) => AdminUser(
        id: asString(j['id']),
        name: asString(j['name']),
        username: asString(j['username']),
        phone: asString(j['phone']),
        status: asString(j['status']),
        createdAt: asDate(j['created_at']),
      );
}

class AdminDevice {
  const AdminDevice({
    required this.id,
    required this.name,
    this.farmId,
    this.lastSeen,
    this.ownerName,
  });
  final String id;
  final String name;
  final String? farmId;
  final DateTime? lastSeen;
  final String? ownerName;

  factory AdminDevice.fromJson(Map<String, dynamic> j) => AdminDevice(
        id: asString(j['id'] ?? j['device_id']),
        name: asString(j['name']),
        farmId: asStringOrNull(j['farm_id']),
        lastSeen: asDate(j['last_seen']),
        ownerName: asStringOrNull(j['owner_name'] ?? j['owner']),
      );
}

class NewDevice {
  const NewDevice({required this.deviceId, required this.deviceKey, this.controlKey = ''});
  final String deviceId;
  final String deviceKey;

  /// Derived by the backend; the firmware is configured with it next to the device key.
  final String controlKey;

  factory NewDevice.fromJson(Map<String, dynamic> j) => NewDevice(
        deviceId: asString(j['device_id']),
        deviceKey: asString(j['device_key']),
        controlKey: asString(j['control_key']),
      );
}

/// Builds the Android SMS-app intent URL: the admin only has to tap send.
Uri buildSmsUri(String phone, String body) {
  final number = phone.replaceAll(RegExp(r'[^0-9+]'), '');
  return Uri.parse('sms:$number?body=${Uri.encodeComponent(body)}');
}
