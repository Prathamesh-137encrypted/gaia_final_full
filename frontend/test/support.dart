import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:gaia_farm/core/drive/joystick_mixer.dart';
import 'package:gaia_farm/core/theme/app_theme.dart';
import 'package:gaia_farm/l10n/app_localizations.dart';
import 'package:gaia_farm/models/account.dart';
import 'package:gaia_farm/models/admin.dart';
import 'package:gaia_farm/models/chat.dart';
import 'package:gaia_farm/models/diagnosis.dart';
import 'package:gaia_farm/models/farm_data.dart';
import 'package:gaia_farm/services/api_exceptions.dart';
import 'package:gaia_farm/services/control_client.dart';
import 'package:gaia_farm/services/gaia_api.dart';
import 'package:gaia_farm/state/app_settings.dart';
import 'package:gaia_farm/state/session_controller.dart';
import 'package:provider/provider.dart';

const testUser = User(
  id: 'u1',
  name: 'Ravi Patil',
  username: 'ravi_p',
  phone: '+919876543210',
  language: 'en',
);

/// In-memory backend double: records calls and returns canned data. Anything a test doesn't
/// need falls through to `noSuchMethod` and fails loudly.
class FakeApi implements GaiaApi {
  // --- configurable behaviour ---
  List<RequestStatus> statusSequence = [RequestStatus.pending];
  int _statusCalls = 0;
  String setupToken = 'setup-token';
  bool loginFails = false;
  bool usernameFree = true;
  HomeData homeData = const HomeData();
  RoverStatus roverStatusData = const RoverStatus();
  List<ChatEvent> chatEvents = const [];
  Diagnosis? diagnosisResult;
  Uint8List? previewBytes;

  // --- recorded calls ---
  final List<String> calls = [];
  String? lastLoginIdentifier;
  String? lastLoginPassword;
  ({String name, String phone, String language})? lastSignup;
  String? lastOtp;
  ({String username, String password})? lastComplete;
  OtpIssue? nextOtpIssue;
  final List<Map<String, bool>> switchCalls = [];
  final List<DriveCommand> driveCalls = [];
  final List<int> obstacleConfigCalls = [];
  final List<String> roverProxyPaths = [];
  double? liveDistanceCm = 200;
  int? liveAgeMs = 100;
  bool liveDriving = false;
  bool roverProxyUnreachable = false;
  int roverStopFailures = 0;
  bool signedOut = false;
  bool hasTokens = false;

  AuthResult get _auth => const AuthResult(
        tokens: AuthTokens(access: 'a', refresh: 'r'),
        user: testUser,
      );

  @override
  Future<bool> hasSession() async => hasTokens;

  @override
  Future<void> signOut() async => signedOut = true;

  @override
  Future<SignupRequest> signupRequest({
    required String name,
    required String phone,
    required String language,
  }) async {
    calls.add('signupRequest');
    lastSignup = (name: name, phone: phone, language: language);
    return const SignupRequest(requestId: 'req1', status: RequestStatus.pending);
  }

  @override
  Future<SignupRequest> signupStatus(String requestId) async {
    final i = _statusCalls < statusSequence.length ? _statusCalls : statusSequence.length - 1;
    _statusCalls++;
    return SignupRequest(requestId: requestId, status: statusSequence[i]);
  }

  @override
  Future<String> verifyOtp({required String requestId, required String otp}) async {
    lastOtp = otp;
    if (otp != '123456') throw const ApiException(ApiErrorKind.conflict, statusCode: 400);
    return setupToken;
  }

  @override
  Future<AuthResult> complete({
    required String setupToken,
    required String username,
    required String password,
  }) async {
    lastComplete = (username: username, password: password);
    return _auth;
  }

  @override
  Future<bool> usernameAvailable(String username) async => usernameFree;

  @override
  Future<AuthResult> login({required String identifier, required String password}) async {
    lastLoginIdentifier = identifier;
    lastLoginPassword = password;
    if (loginFails) throw const ApiException(ApiErrorKind.unauthorized, statusCode: 401);
    hasTokens = true;
    return _auth;
  }

  @override
  Future<SignupRequest> resetRequest(String phone) async =>
      const SignupRequest(requestId: 'reset1', status: RequestStatus.pending);

  @override
  Future<Profile> me() async =>
      const Profile(user: testUser, farm: Farm(id: 'f1', name: 'Green Acres'));

  @override
  Future<Profile> updateMe({
    String? name,
    String? language,
    String? theme,
    Map<String, dynamic>? farm,
  }) async =>
      const Profile(user: testUser, farm: Farm(id: 'f1', name: 'Green Acres'));

  @override
  Future<HomeData> home() async => homeData;

  @override
  Future<RoverStatus> roverStatus() async => roverStatusData;

  @override
  Future<void> setSwitches(Map<String, bool> switches) async => switchCalls.add(switches);

  @override
  Future<Uint8List?> roverPreview() async => previewBytes;

  @override
  Future<void> roverDrive(DriveCommand command) async {
    roverProxyPaths.add('POST /api/v1/rover/drive');
    if (roverProxyUnreachable) throw const ApiException(ApiErrorKind.network);
    driveCalls.add(command);
  }

  @override
  Future<void> roverStop() async {
    roverProxyPaths.add('POST /api/v1/rover/stop');
    if (roverProxyUnreachable) throw const ApiException(ApiErrorKind.network);
    if (roverStopFailures > 0) {
      roverStopFailures--;
      throw const ApiException(ApiErrorKind.server, statusCode: 502);
    }
  }

  @override
  Future<RoverLiveState> roverState() async {
    roverProxyPaths.add('GET /api/v1/rover/state');
    if (roverProxyUnreachable) throw const ApiException(ApiErrorKind.network);
    return RoverLiveState(
      distanceCm: liveDistanceCm,
      obstacle: false,
      driving: liveDriving,
      left: 0,
      right: 0,
      ageMs: liveAgeMs,
    );
  }

  @override
  Future<void> roverSetObstacleCm(int cm) async {
    roverProxyPaths.add('POST /api/v1/rover/config');
    if (roverProxyUnreachable) throw const ApiException(ApiErrorKind.network);
    obstacleConfigCalls.add(cm.clamp(5, 100));
  }

  @override
  Stream<ChatEvent> chatStream({String? sessionId, required String message}) =>
      Stream.fromIterable(chatEvents);

  @override
  Future<List<ChatSessionInfo>> chatSessions() async => const [];

  @override
  Future<List<Diagnosis>> diagnoses() async => const [];

  @override
  Future<Map<String, dynamic>> capabilities() async => {};

  // --- admin ---
  bool adminLoginFails = false;
  List<AdminRequest> adminRequestList = [];
  final List<String> adminActions = [];

  @override
  Future<void> adminLogin({required String username, required String password}) async {
    if (adminLoginFails) throw const ApiException(ApiErrorKind.unauthorized, statusCode: 401);
  }

  @override
  void adminLogout() => adminActions.add('logout');

  @override
  Future<AdminOverview> adminOverview() async =>
      const AdminOverview(activeUsers: 4, pendingRequests: 1, roversOnline: 1);

  @override
  Future<List<AdminRequest>> adminRequests(String status) async => adminRequestList;

  @override
  Future<OtpIssue> adminSendOtp(String requestId) async {
    adminActions.add('send:$requestId');
    return nextOtpIssue ??
        const OtpIssue(
          otp: '123456',
          message: 'GAIA: Your verification code is 123456. Valid for 10 minutes. Do not share it.',
          phone: '+919876543210',
        );
  }

  @override
  Future<void> adminReject(String requestId) async => adminActions.add('reject:$requestId');

  List<AdminUser> adminUserList = const [];

  @override
  Future<List<AdminUser>> adminUsers() async => adminUserList;

  @override
  Future<void> adminDisableUser(String userId) async => adminActions.add('disable:$userId');

  final List<({String text, String language})> ttsCalls = [];
  Uint8List ttsAudio = Uint8List.fromList(<int>[82, 73, 70, 70, 0, 0, 0, 0, 87, 65, 86, 69]);
  Object? ttsError;

  @override
  Future<Uint8List> synthesizeSpeech({
    required String text,
    required String language,
  }) async {
    ttsCalls.add((text: text, language: language));
    if (ttsError != null) throw ttsError!;
    return ttsAudio;
  }

  @override
  Future<List<AdminDevice>> adminDevices() async => const [];

  @override
  Future<NewDevice> adminCreateDevice({required String userId, required String name}) async =>
      const NewDevice(deviceId: 'rover-01', deviceKey: 'devkey', controlKey: 'ctlkey');

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// Wraps [child] with localization, theme and the providers every screen expects.
Widget wrapApp(
  Widget child, {
  FakeApi? api,
  AppSettings? settings,
  SessionController? session,
  Locale locale = const Locale('en'),
  ThemeData? theme,
}) {
  final a = api ?? FakeApi();
  final s = settings ?? AppSettings();
  final sess = session ?? SessionController(api: a, settings: s);
  return MultiProvider(
    providers: [
      ChangeNotifierProvider.value(value: s),
      Provider<GaiaApi>.value(value: a),
      ChangeNotifierProvider.value(value: sess),
    ],
    child: MaterialApp(
      theme: theme ?? AppTheme.light(),
      locale: locale,
      supportedLocales: AppL10n.supportedLocales,
      localizationsDelegates: const [
        AppL10n.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: child,
    ),
  );
}

/// A small, valid 1x1 PNG so Image.memory has something to decode.
final Uint8List tinyPng = Uint8List.fromList(const [
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44,
  0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F,
  0x15, 0xC4, 0x89, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0xF8,
  0xFF, 0xFF, 0x3F, 0x00, 0x05, 0xFE, 0x02, 0xFE, 0xA7, 0x35, 0x81, 0x84, 0x00, 0x00, 0x00,
  0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
]);
