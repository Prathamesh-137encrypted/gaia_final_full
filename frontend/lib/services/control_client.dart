import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../core/drive/joystick_mixer.dart';
import '../models/json_utils.dart';
import 'api_exceptions.dart';

/// Result of `GET <rover>/api/state`.
class RoverLiveState {
  const RoverLiveState({
    this.distanceCm,
    this.obstacle = false,
    this.driving = false,
    this.left = 0,
    this.right = 0,
    this.ageMs,
  });

  final double? distanceCm;
  final bool obstacle;
  final bool driving;
  final int left;
  final int right;
  final int? ageMs;

  factory RoverLiveState.fromJson(Map<String, dynamic> j) => RoverLiveState(
        distanceCm: asDoubleOrNull(j['distance_cm']),
        obstacle: asBool(j['obstacle']),
        driving: asBool(j['driving']),
        left: asInt(j['left']),
        right: asInt(j['right']),
        ageMs: asIntOrNull(j['age_ms']),
      );
}

/// Talks straight to the ESP32 control server (`http://<rover_ip>:82`), never through the backend:
/// a joystick needs ~120 ms round trips. Every call carries `X-Control-Key`.
class ControlClient {
  ControlClient({required String baseUrl, required this.key, http.Client? client})
      : baseUrl = baseUrl.trim().replaceAll(RegExp(r'/+$'), ''),
        _http = client ?? http.Client();

  final String baseUrl;
  final String key;
  final http.Client _http;

  static const _fast = Duration(milliseconds: 900);
  static const _slow = Duration(seconds: 3);

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        'X-Control-Key': key,
      };

  Future<http.Response> _send(
    String method,
    String path, {
    Object? body,
    Duration timeout = _fast,
  }) async {
    final req = http.Request(method, Uri.parse('$baseUrl$path'))..headers.addAll(_headers);
    if (body != null) req.body = jsonEncode(body);
    try {
      final streamed = await _http.send(req).timeout(timeout);
      final res = await http.Response.fromStream(streamed).timeout(timeout);
      if (res.statusCode < 200 || res.statusCode >= 300) {
        throw ApiException(ApiException.kindForStatus(res.statusCode),
            statusCode: res.statusCode);
      }
      return res;
    } on ApiException {
      rethrow;
    } on TimeoutException {
      throw const ApiException(ApiErrorKind.network);
    } catch (_) {
      throw const ApiException(ApiErrorKind.network);
    }
  }

  Future<void> drive(DriveCommand command) async {
    await _send('POST', '/api/drive', body: command.toJson());
  }

  Future<void> stop() async {
    await _send('POST', '/api/stop', timeout: _slow);
  }

  Future<RoverLiveState> state() async {
    final res = await _send('GET', '/api/state');
    return RoverLiveState.fromJson(asMap(jsonDecode(utf8.decode(res.bodyBytes))));
  }

  Future<void> setObstacleCm(int cm) async {
    await _send('POST', '/api/config', body: {'obstacle_cm': cm.clamp(5, 100)}, timeout: _slow);
  }

  void close() => _http.close();
}
