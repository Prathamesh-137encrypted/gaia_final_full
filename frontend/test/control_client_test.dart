import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/joystick_mixer.dart';
import 'package:gaia_farm/services/api_exceptions.dart';
import 'package:gaia_farm/services/control_client.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  late List<http.Request> seen;

  ControlClient clientFor(http.Response Function(http.Request) handler) {
    seen = [];
    return ControlClient(
      baseUrl: 'http://192.168.1.50:82/',
      key: 'abc123',
      client: MockClient((req) async {
        seen.add(req);
        return handler(req);
      }),
    );
  }

  test('drive posts throttle/steer JSON with the control key header', () async {
    final c = clientFor((_) => http.Response('{"ok":true}', 200));
    await c.drive(const DriveCommand(0.5, -0.2));
    expect(seen, hasLength(1));
    expect(seen.single.method, 'POST');
    expect(seen.single.url.toString(), 'http://192.168.1.50:82/api/drive');
    expect(seen.single.headers['X-Control-Key'], 'abc123');
    expect(jsonDecode(seen.single.body), {'throttle': 0.5, 'steer': -0.2});
  });

  test('stop posts /api/stop', () async {
    final c = clientFor((_) => http.Response('{"ok":true}', 200));
    await c.stop();
    expect(seen.single.url.path, '/api/stop');
    expect(seen.single.method, 'POST');
    expect(seen.single.headers['X-Control-Key'], 'abc123');
  });

  test('state parses the contract fields, including a null distance', () async {
    final c = clientFor((_) => http.Response(
          '{"distance_cm":null,"obstacle":false,"driving":true,"left":120,"right":-120,"age_ms":340}',
          200,
        ));
    final s = await c.state();
    expect(s.distanceCm, isNull);
    expect(s.obstacle, isFalse);
    expect(s.driving, isTrue);
    expect(s.left, 120);
    expect(s.right, -120);
    expect(s.ageMs, 340);
    expect(seen.single.method, 'GET');
    expect(seen.single.url.path, '/api/state');
  });

  test('state parses a numeric distance and obstacle flag', () async {
    final c = clientFor((_) => http.Response(
          '{"distance_cm":18.5,"obstacle":true,"driving":false,"left":0,"right":0,"age_ms":90}',
          200,
        ));
    final s = await c.state();
    expect(s.distanceCm, 18.5);
    expect(s.obstacle, isTrue);
  });

  test('obstacle distance is clamped to 5..100 cm', () async {
    final c = clientFor((_) => http.Response('{"ok":true}', 200));
    await c.setObstacleCm(500);
    await c.setObstacleCm(1);
    await c.setObstacleCm(35);
    expect(seen.map((r) => jsonDecode(r.body)['obstacle_cm']), [100, 5, 35]);
    expect(seen.first.url.path, '/api/config');
  });

  test('a wrong key surfaces as unauthorized', () async {
    final c = clientFor((_) => http.Response('{"error":"key"}', 401));
    await expectLater(
      c.drive(DriveCommand.stop),
      throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.unauthorized)),
    );
  });

  test('an unreachable rover surfaces as a network error', () async {
    seen = [];
    final c = ControlClient(
      baseUrl: 'http://10.0.0.9:82',
      key: 'k',
      client: MockClient((_) async => throw http.ClientException('no route')),
    );
    await expectLater(
      c.state(),
      throwsA(isA<ApiException>().having((e) => e.isNetwork, 'isNetwork', isTrue)),
    );
  });
}
