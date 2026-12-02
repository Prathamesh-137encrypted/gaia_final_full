import 'dart:typed_data';

import '../core/drive/joystick_mixer.dart';
import '../models/account.dart';
import '../models/admin.dart';
import '../models/chat.dart';
import '../models/diagnosis.dart';
import '../models/farm_data.dart';
import 'control_client.dart';

/// Everything the app needs from the backend. Controllers depend on this interface only,
/// so tests inject a fake and the real [ApiClient] stays a thin HTTP layer.
abstract class GaiaApi {
  // --- session ---
  Future<bool> hasSession();
  Future<void> signOut();

  // --- auth (no token) ---
  Future<SignupRequest> signupRequest({
    required String name,
    required String phone,
    required String language,
  });
  Future<SignupRequest> signupStatus(String requestId);
  Future<String> verifyOtp({required String requestId, required String otp});
  Future<AuthResult> complete({
    required String setupToken,
    required String username,
    required String password,
  });
  Future<bool> usernameAvailable(String username);
  Future<AuthResult> login({required String identifier, required String password});
  Future<SignupRequest> resetRequest(String phone);

  // --- profile ---
  Future<Profile> me();
  Future<Profile> updateMe({
    String? name,
    String? language,
    String? theme,
    Map<String, dynamic>? farm,
  });

  // --- farm data ---
  Future<HomeData> home();
  Future<SensorSeries> series(String sensor, String range);
  Future<void> addNote(String text);

  // --- rover ---
  Future<RoverStatus> roverStatus();
  Future<void> setSwitches(Map<String, bool> switches);
  Future<Uint8List?> roverPreview();
  Future<int> requestCapture();
  Future<CaptureStatus> captureStatus(int requestId);
  Future<Uint8List?> captureImage(int requestId);
  Future<void> roverDrive(DriveCommand command);
  Future<void> roverStop();
  Future<RoverLiveState> roverState();
  Future<void> roverSetObstacleCm(int cm);

  // --- chat ---
  Stream<ChatEvent> chatStream({String? sessionId, required String message});
  Future<List<ChatSessionInfo>> chatSessions();
  Future<List<ChatMessage>> chatMessages(String sessionId);

  // --- diagnose ---
  Future<String> createDiagnosis({
    Uint8List? imageBytes,
    String? imageName,
    int? captureRequestId,
    String? cropHint,
  });
  Future<Diagnosis> diagnosis(String id);
  Future<List<Diagnosis>> diagnoses();
  Future<Uint8List?> diagnosisImage(String id);

  // --- system ---
  Future<Map<String, dynamic>> capabilities();
  Future<Uint8List> synthesizeSpeech({required String text, required String language});

  // --- admin (token kept in memory only) ---
  Future<void> adminLogin({required String username, required String password});
  void adminLogout();
  Future<AdminOverview> adminOverview();
  Future<List<AdminRequest>> adminRequests(String status);
  Future<OtpIssue> adminSendOtp(String requestId);
  Future<void> adminReject(String requestId);
  Future<List<AdminUser>> adminUsers();
  Future<void> adminDisableUser(String userId);
  Future<NewDevice> adminCreateDevice({required String userId, required String name});
  Future<List<AdminDevice>> adminDevices();
}
