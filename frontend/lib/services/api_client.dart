import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../core/drive/joystick_mixer.dart';
import '../models/account.dart';
import '../models/admin.dart';
import '../models/chat.dart';
import '../models/diagnosis.dart';
import '../models/display.dart';
import '../models/farm_data.dart';
import '../models/json_utils.dart';
import 'api_exceptions.dart';
import 'control_client.dart';
import 'gaia_api.dart';
import 'sse_parser.dart';
import 'token_store.dart';

enum _Auth { none, user, admin }

/// Thin HTTP layer for the GAIA backend (`/api/v1`). Handles bearer tokens, a single
/// automatic refresh on 401, error mapping and the chat SSE stream.
class ApiClient implements GaiaApi {
  ApiClient({
    required String Function() baseUrl,
    required TokenStore tokenStore,
    http.Client? client,
    this.onSessionExpired,
  })  : _baseUrl = baseUrl,
        _tokens = tokenStore,
        _http = client ?? http.Client();

  final String Function() _baseUrl;
  final TokenStore _tokens;
  final http.Client _http;

  /// Called when the refresh token no longer works; the app returns to sign-in.
  final void Function()? onSessionExpired;

  AuthTokens? _cached;
  String? _adminToken;
  Future<bool>? _refreshing;

  static const _timeout = Duration(seconds: 30);
  static const _chatTimeout = Duration(minutes: 6);
  static const _roverFastTimeout = Duration(milliseconds: 900);
  static const _roverSlowTimeout = Duration(seconds: 3);

  // ---------------------------------------------------------------- tokens

  Future<AuthTokens?> _currentTokens() async => _cached ??= await _tokens.read();

  Future<void> saveTokens(AuthTokens t) async {
    _cached = t;
    await _tokens.write(t);
  }

  Future<void> clearTokens() async {
    _cached = null;
    await _tokens.clear();
  }

  @override
  Future<bool> hasSession() async => (await _currentTokens()) != null;

  @override
  Future<void> signOut() => clearTokens();

  Future<bool> _refresh() {
    return _refreshing ??= () async {
      try {
        final t = await _currentTokens();
        if (t == null) return false;
        final res = await _raw(
          'POST',
          '/auth/refresh',
          body: {'refresh_token': t.refresh},
          auth: _Auth.none,
        );
        final j = asMap(res);
        final access = asString(j['access_token']);
        if (access.isEmpty) return false;
        await saveTokens(AuthTokens(
          access: access,
          refresh: asString(j['refresh_token'], t.refresh),
        ));
        return true;
      } on ApiException {
        return false;
      } finally {
        _refreshing = null;
      }
    }();
  }

  // ------------------------------------------------------------- transport

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = _baseUrl().trim().replaceAll(RegExp(r'/+$'), '');
    return Uri.parse('$base/api/v1$path').replace(queryParameters: query);
  }

  Future<Map<String, String>> _headers(_Auth auth, {bool json = true}) async {
    final h = <String, String>{if (json) 'Content-Type': 'application/json'};
    if (auth == _Auth.user) {
      final t = await _currentTokens();
      if (t != null) h['Authorization'] = 'Bearer ${t.access}';
    } else if (auth == _Auth.admin && _adminToken != null) {
      h['Authorization'] = 'Bearer $_adminToken';
    }
    return h;
  }

  Never _throwFor(http.BaseResponse res, String body) {
    String? detail;
    try {
      final j = jsonDecode(body);
      if (j is Map) {
        final d = j['detail'];
        detail = d is String ? d : d?.toString();
      }
    } catch (_) {}
    throw ApiException(
      ApiException.kindForStatus(res.statusCode),
      statusCode: res.statusCode,
      detail: detail,
    );
  }

  /// One request, no refresh handling. Returns decoded JSON (or raw bytes for [bytes]).
  Future<Object?> _raw(
    String method,
    String path, {
    Object? body,
    Map<String, String>? query,
    _Auth auth = _Auth.user,
    bool bytes = false,
    Duration timeout = _timeout,
  }) async {
    final req = http.Request(method, _uri(path, query));
    req.headers.addAll(await _headers(auth));
    if (body != null) req.body = jsonEncode(body);
    try {
      final streamed = await _http.send(req).timeout(timeout);
      final res = await http.Response.fromStream(streamed).timeout(timeout);
      if (res.statusCode == 404 && bytes) return null;
      if (res.statusCode < 200 || res.statusCode >= 300) {
        _throwFor(res, utf8.decode(res.bodyBytes, allowMalformed: true));
      }
      if (bytes) return res.bodyBytes;
      if (res.bodyBytes.isEmpty) return null;
      return jsonDecode(utf8.decode(res.bodyBytes));
    } on ApiException {
      rethrow;
    } on TimeoutException {
      throw const ApiException(ApiErrorKind.network);
    } on http.ClientException {
      throw const ApiException(ApiErrorKind.network);
    } on FormatException {
      throw const ApiException(ApiErrorKind.server);
    } catch (e) {
      if (e is ApiException) rethrow;
      throw const ApiException(ApiErrorKind.network);
    }
  }

  Future<Object?> _call(
    String method,
    String path, {
    Object? body,
    Map<String, String>? query,
    _Auth auth = _Auth.user,
    bool bytes = false,
    Duration timeout = _timeout,
  }) async {
    try {
      return await _raw(method, path,
          body: body, query: query, auth: auth, bytes: bytes, timeout: timeout);
    } on ApiException catch (e) {
      if (e.isUnauthorized && auth == _Auth.user) {
        if (await _refresh()) {
          return _raw(method, path,
              body: body, query: query, auth: auth, bytes: bytes, timeout: timeout);
        }
        await clearTokens();
        onSessionExpired?.call();
      }
      rethrow;
    }
  }

  Future<Map<String, dynamic>> _obj(Future<Object?> f) async => asMap(await f);

  List<Map<String, dynamic>> _list(Object? v) {
    if (v is Map && v['items'] is List) return asMapList(v['items']);
    return asMapList(v);
  }

  // ------------------------------------------------------------------ auth

  @override
  Future<SignupRequest> signupRequest({
    required String name,
    required String phone,
    required String language,
  }) async =>
      SignupRequest.fromJson(await _obj(_call('POST', '/auth/signup-request',
          body: {'name': name, 'phone': phone, 'language': language}, auth: _Auth.none)));

  @override
  Future<SignupRequest> signupStatus(String requestId) async {
    final j = await _obj(_call('GET', '/auth/signup-request/$requestId', auth: _Auth.none));
    return SignupRequest.fromJson({'request_id': requestId, ...j});
  }

  @override
  Future<String> verifyOtp({required String requestId, required String otp}) async {
    final j = await _obj(_call('POST', '/auth/verify-otp',
        body: {'request_id': requestId, 'otp': otp}, auth: _Auth.none));
    return asString(j['setup_token']);
  }

  @override
  Future<AuthResult> complete({
    required String setupToken,
    required String username,
    required String password,
  }) async {
    final r = AuthResult.fromJson(await _obj(_call('POST', '/auth/complete',
        body: {'setup_token': setupToken, 'username': username, 'password': password},
        auth: _Auth.none)));
    await saveTokens(r.tokens);
    return r;
  }

  @override
  Future<bool> usernameAvailable(String username) async {
    final j = await _obj(_call('GET', '/auth/username-available',
        query: {'u': username}, auth: _Auth.none));
    return asBool(j['available']);
  }

  @override
  Future<AuthResult> login({required String identifier, required String password}) async {
    final r = AuthResult.fromJson(await _obj(_call('POST', '/auth/login',
        body: {'identifier': identifier, 'password': password}, auth: _Auth.none)));
    await saveTokens(r.tokens);
    return r;
  }

  @override
  Future<SignupRequest> resetRequest(String phone) async => SignupRequest.fromJson(
      await _obj(_call('POST', '/auth/reset-request', body: {'phone': phone}, auth: _Auth.none)));

  // --------------------------------------------------------------- profile

  @override
  Future<Profile> me() async => Profile.fromJson(await _obj(_call('GET', '/me')));

  @override
  Future<Profile> updateMe({
    String? name,
    String? language,
    String? theme,
    Map<String, dynamic>? farm,
  }) async {
    final body = <String, dynamic>{
      if (name != null) 'name': name,
      if (language != null) 'language': language,
      if (theme != null) 'theme': theme,
      if (farm != null) 'farm': farm,
    };
    return Profile.fromJson(await _obj(_call('PATCH', '/me', body: body)));
  }

  // ------------------------------------------------------------- farm data

  @override
  Future<HomeData> home() async => HomeData.fromJson(await _obj(_call('GET', '/home')));

  @override
  Future<SensorSeries> series(String sensor, String range) async => SensorSeries.fromJson(
      await _obj(_call('GET', '/sensors/$sensor/series', query: {'range': range})));

  @override
  Future<void> addNote(String text) async {
    await _call('POST', '/notes', body: {'text': text});
  }

  // ----------------------------------------------------------------- rover

  @override
  Future<RoverStatus> roverStatus() async =>
      RoverStatus.fromJson(await _obj(_call('GET', '/rover/status')));

  @override
  Future<void> setSwitches(Map<String, bool> switches) async {
    await _call('POST', '/rover/switches', body: switches);
  }

  @override
  Future<Uint8List?> roverPreview() async =>
      await _call('GET', '/rover/preview', bytes: true) as Uint8List?;

  @override
  Future<int> requestCapture() async {
    final j = await _obj(_call('POST', '/rover/capture'));
    return asInt(j['request_id']);
  }

  @override
  Future<CaptureStatus> captureStatus(int requestId) async {
    final j = await _obj(_call('GET', '/rover/capture/$requestId'));
    return parseCaptureStatus(j['status']);
  }

  @override
  Future<Uint8List?> captureImage(int requestId) async =>
      await _call('GET', '/rover/capture/$requestId/image', bytes: true) as Uint8List?;

  @override
  Future<void> roverDrive(DriveCommand command) async {
    await _call('POST', '/rover/drive', body: command.toJson(), timeout: _roverFastTimeout);
  }

  @override
  Future<void> roverStop() async {
    await _call('POST', '/rover/stop', timeout: _roverSlowTimeout);
  }

  @override
  Future<RoverLiveState> roverState() async =>
      RoverLiveState.fromJson(await _obj(_call('GET', '/rover/state', timeout: _roverFastTimeout)));

  @override
  Future<void> roverSetObstacleCm(int cm) async {
    await _call('POST', '/rover/config',
        body: {'obstacle_cm': cm.clamp(5, 100)}, timeout: _roverSlowTimeout);
  }

  // ------------------------------------------------------------------ chat

  @override
  Stream<ChatEvent> chatStream({String? sessionId, required String message}) async* {
    final req = http.Request('POST', _uri('/chat/stream'));
    req.headers.addAll(await _headers(_Auth.user));
    req.headers['Accept'] = 'text/event-stream';
    req.body = jsonEncode({if (sessionId != null) 'session_id': sessionId, 'message': message});

    http.StreamedResponse res;
    try {
      res = await _http.send(req).timeout(_timeout);
    } on TimeoutException {
      throw const ApiException(ApiErrorKind.network);
    } on http.ClientException {
      throw const ApiException(ApiErrorKind.network);
    }
    if (res.statusCode == 401) {
      if (await _refresh()) {
        yield* chatStream(sessionId: sessionId, message: message);
        return;
      }
      await clearTokens();
      onSessionExpired?.call();
    }
    if (res.statusCode < 200 || res.statusCode >= 300) {
      final body = await res.stream.bytesToString();
      _throwFor(res, body);
    }

    // The server may answer plain JSON (older gateway): convert it to a single final event.
    final type = res.headers['content-type'] ?? '';
    if (!type.contains('text/event-stream')) {
      final body = await res.stream.bytesToString();
      yield ChatFinalEvent(AgentResponse.fromJson(asMap(jsonDecode(body))));
      return;
    }

    final parser = SseParser();
    try {
      await for (final chunk in res.stream.transform(utf8.decoder).timeout(_chatTimeout)) {
        for (final e in parser.add(chunk)) {
          final event = parseChatEvent(e);
          if (event != null) yield event;
        }
      }
    } on TimeoutException {
      throw const ApiException(ApiErrorKind.network);
    } on http.ClientException {
      throw const ApiException(ApiErrorKind.network);
    }
  }

  @override
  Future<List<ChatSessionInfo>> chatSessions() async =>
      _list(await _call('GET', '/chat/sessions')).map(ChatSessionInfo.fromJson).toList();

  @override
  Future<List<ChatMessage>> chatMessages(String sessionId) async {
    final j = await _call('GET', '/chat/sessions/$sessionId');
    final list = j is Map ? asMapList(j['messages']) : _list(j);
    return list.map(ChatMessage.fromJson).toList();
  }

  // -------------------------------------------------------------- diagnose

  @override
  Future<String> createDiagnosis({
    Uint8List? imageBytes,
    String? imageName,
    int? captureRequestId,
    String? cropHint,
  }) async {
    // A multipart request can only be sent once, so build a fresh one per attempt.
    Future<http.Response> send() async {
      final r = http.MultipartRequest('POST', _uri('/diagnoses'));
      r.headers.addAll(await _headers(_Auth.user, json: false));
      if (cropHint != null && cropHint.trim().isNotEmpty) r.fields['crop_hint'] = cropHint.trim();
      if (captureRequestId != null) {
        r.fields['capture_request_id'] = '$captureRequestId';
      } else if (imageBytes != null) {
        r.files.add(http.MultipartFile.fromBytes('image', imageBytes,
            filename: imageName ?? 'leaf.jpg'));
      }
      final s = await _http.send(r).timeout(const Duration(seconds: 90));
      return http.Response.fromStream(s);
    }

    try {
      var res = await send();
      if (res.statusCode == 401 && await _refresh()) res = await send();
      if (res.statusCode < 200 || res.statusCode >= 300) {
        _throwFor(res, utf8.decode(res.bodyBytes, allowMalformed: true));
      }
      return asString(asMap(jsonDecode(utf8.decode(res.bodyBytes)))['id']);
    } on ApiException {
      rethrow;
    } on TimeoutException {
      throw const ApiException(ApiErrorKind.network);
    } on http.ClientException {
      throw const ApiException(ApiErrorKind.network);
    }
  }

  @override
  Future<Diagnosis> diagnosis(String id) async =>
      Diagnosis.fromJson(await _obj(_call('GET', '/diagnoses/$id')));

  @override
  Future<List<Diagnosis>> diagnoses() async =>
      _list(await _call('GET', '/diagnoses')).map(Diagnosis.fromJson).toList();

  @override
  Future<Uint8List?> diagnosisImage(String id) async =>
      await _call('GET', '/diagnoses/$id/image', bytes: true) as Uint8List?;

  // ---------------------------------------------------------------- system

  @override
  Future<Map<String, dynamic>> capabilities() async => _obj(_call('GET', '/capabilities'));

  @override
  Future<Uint8List> synthesizeSpeech({required String text, required String language}) async {
    final res = await _call(
      'POST',
      '/tts',
      body: {'text': text, 'language': language},
      bytes: true,
      timeout: _timeout,
    );
    if (res is Uint8List && res.isNotEmpty) return res;
    throw const ApiException(ApiErrorKind.server);
  }

  // ----------------------------------------------------------------- admin

  @override
  Future<void> adminLogin({required String username, required String password}) async {
    final j = await _obj(_call('POST', '/admin/login',
        body: {'username': username, 'password': password}, auth: _Auth.none));
    _adminToken = asString(j['admin_token']);
  }

  @override
  void adminLogout() => _adminToken = null;

  @override
  Future<AdminOverview> adminOverview() async =>
      AdminOverview.fromJson(await _obj(_call('GET', '/admin/overview', auth: _Auth.admin)));

  @override
  Future<List<AdminRequest>> adminRequests(String status) async =>
      _list(await _call('GET', '/admin/requests', query: {'status': status}, auth: _Auth.admin))
          .map(AdminRequest.fromJson)
          .toList();

  @override
  Future<OtpIssue> adminSendOtp(String requestId) async => OtpIssue.fromJson(
      await _obj(_call('POST', '/admin/requests/$requestId/send-otp', auth: _Auth.admin)));

  @override
  Future<void> adminReject(String requestId) async {
    await _call('POST', '/admin/requests/$requestId/reject', auth: _Auth.admin);
  }

  @override
  Future<List<AdminUser>> adminUsers() async =>
      _list(await _call('GET', '/admin/users', auth: _Auth.admin)).map(AdminUser.fromJson).toList();

  @override
  Future<void> adminDisableUser(String userId) async {
    await _call('POST', '/admin/users/$userId/disable', auth: _Auth.admin);
  }

  @override
  Future<NewDevice> adminCreateDevice({required String userId, required String name}) async =>
      NewDevice.fromJson(await _obj(_call('POST', '/admin/devices',
          body: {'user_id': userId, 'name': name}, auth: _Auth.admin)));

  @override
  Future<List<AdminDevice>> adminDevices() async =>
      _list(await _call('GET', '/admin/devices', auth: _Auth.admin))
          .map(AdminDevice.fromJson)
          .toList();
}

/// Maps one SSE frame from `/chat/stream` to a typed event (null for unknown frames).
ChatEvent? parseChatEvent(SseEvent e) {
  Map<String, dynamic> data;
  try {
    data = asMap(jsonDecode(e.data));
  } catch (_) {
    return null;
  }
  switch (e.event) {
    case 'session':
      final id = asString(data['session_id'] ?? data['id']);
      return id.isEmpty ? null : ChatSessionEvent(id);
    case 'stage':
      return ChatStageEvent(asString(data['name']), asString(data['label']));
    case 'final':
      final inner = data['response'] is Map ? asMap(data['response']) : data;
      final merged = {
        ...inner,
        if (data['session_id'] != null) 'session_id': data['session_id'],
        if (data['message_id'] != null) 'message_id': data['message_id'],
      };
      return ChatFinalEvent(AgentResponse.fromJson(merged));
    case 'error':
      return ChatErrorEvent(asString(data['reason'], 'error'));
    default:
      return null;
  }
}
