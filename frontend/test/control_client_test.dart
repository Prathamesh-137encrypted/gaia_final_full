import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/joystick_mixer.dart';
import 'package:gaia_farm/models/account.dart';
import 'package:gaia_farm/services/api_client.dart';
import 'package:gaia_farm/services/api_exceptions.dart';
import 'package:gaia_farm/services/token_store.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  late List<http.Request> seen;

  Future<ApiClient> clientFor(http.Response Function(http.Request) handler) async {
    seen = [];
    final tokens = MemoryTokenStore();
    await tokens.write(const AuthTokens(access: 'jwt-access', refresh: 'jwt-refresh'));
    return ApiClient(
      baseUrl: () => 'http://192.168.0.247:8000/',
      tokenStore: tokens,
      client: MockClient((req) async {
        seen.add(req);
        return handler(req);
      }),
    );
  }

  test('roverDrive posts through authenticated Backend proxy without device or control keys', () async {
    final c = await clientFor((_) => http.Response('{"ok":true}', 200));
    await c.roverDrive(const DriveCommand(0.5, -0.2));
    expect(seen, hasLength(1));
    expect(seen.single.method, 'POST');
    expect(seen.single.url.toString(), 'http://192.168.0.247:8000/api/v1/rover/drive');
    expect(seen.single.headers['Authorization'], 'Bearer jwt-access');
    expect(seen.single.headers.containsKey('X-Control-Key'), isFalse);
    expect(seen.single.headers.containsKey('X-Device-Key'), isFalse);
    expect(jsonDecode(seen.single.body), {'throttle': 0.5, 'steer': -0.2});
  });

  test('roverStop posts /api/v1/rover/stop with Bearer auth only', () async {
    final c = await clientFor((_) => http.Response('{"ok":true}', 200));
    await c.roverStop();
    expect(seen.single.url.path, '/api/v1/rover/stop');
    expect(seen.single.method, 'POST');
    expect(seen.single.headers['Authorization'], 'Bearer jwt-access');
    expect(seen.single.headers.containsKey('X-Control-Key'), isFalse);
  });

  test('roverState parses the contract fields, including a null distance', () async {
    final c = await clientFor((_) => http.Response(
          '{"distance_cm":null,"obstacle":false,"driving":true,"left":120,"right":-120,"age_ms":340}',
          200,
        ));
    final s = await c.roverState();
    expect(s.distanceCm, isNull);
    expect(s.obstacle, isFalse);
    expect(s.driving, isTrue);
    expect(s.left, 120);
    expect(s.right, -120);
    expect(s.ageMs, 340);
    expect(seen.single.method, 'GET');
    expect(seen.single.url.path, '/api/v1/rover/state');
    expect(seen.single.headers.containsKey('X-Control-Key'), isFalse);
  });

  test('roverState parses a numeric distance and obstacle flag', () async {
    final c = await clientFor((_) => http.Response(
          '{"distance_cm":18.5,"obstacle":true,"driving":false,"left":0,"right":0,"age_ms":90}',
          200,
        ));
    final s = await c.roverState();
    expect(s.distanceCm, 18.5);
    expect(s.obstacle, isTrue);
  });

  test('obstacle distance is clamped to 5..100 cm via /api/v1/rover/config', () async {
    final c = await clientFor((_) => http.Response('{"ok":true}', 200));
    await c.roverSetObstacleCm(500);
    await c.roverSetObstacleCm(1);
    await c.roverSetObstacleCm(35);
    expect(seen.map((r) => jsonDecode(r.body)['obstacle_cm']), [100, 5, 35]);
    expect(seen.first.url.path, '/api/v1/rover/config');
    expect(seen.first.headers.containsKey('X-Control-Key'), isFalse);
  });

  test('an unavailable proxied rover surfaces as a server error', () async {
    final c = await clientFor((_) => http.Response('{"detail":"rover_unreachable"}', 502));
    await expectLater(
      c.roverDrive(DriveCommand.stop),
      throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.server)),
    );
  });

  test('a network error surfaces as network', () async {
    final tokens = MemoryTokenStore();
    await tokens.write(const AuthTokens(access: 'jwt-access', refresh: 'jwt-refresh'));
    final c = ApiClient(
      baseUrl: () => 'http://192.168.0.247:8000',
      tokenStore: tokens,
      client: MockClient((_) async => throw http.ClientException('no route')),
    );
    await expectLater(
      c.roverState(),
      throwsA(isA<ApiException>().having((e) => e.isNetwork, 'isNetwork', isTrue)),
    );
  });
}
