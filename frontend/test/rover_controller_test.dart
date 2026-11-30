import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/joystick_mixer.dart';
import 'package:gaia_farm/core/drive/obstacle_alert.dart';
import 'package:gaia_farm/models/farm_data.dart';
import 'package:gaia_farm/state/rover_controller.dart';

import 'support.dart';

const _control = ControlInfo(available: true, via: 'backend');

RoverStatus _status({
  ControlInfo? control = _control,
  bool online = true,
  double? distance,
  bool driving = false,
}) =>
    RoverStatus(
      online: online,
      deviceId: 'rover-01',
      control: control,
      distanceCm: distance,
      driving: driving,
    );

RoverController _controller(
  FakeApi api, {
  DateTime Function()? clock,
  void Function()? onDanger,
  int stopAttempts = 3,
}) =>
    RoverController(
      api: api,
      onDanger: onDanger,
      clock: clock,
      statusInterval: Duration.zero,
      previewInterval: Duration.zero,
      liveInterval: Duration.zero,
      driveInterval: const Duration(hours: 1),
      captureInterval: Duration.zero,
      stopAttempts: stopAttempts,
      stopRetryDelay: Duration.zero,
    );

Future<void> _settle() => Future<void>.delayed(Duration.zero);

void main() {
  // The controller schedules post-frame notifications, so it needs a (test) binding.
  TestWidgetsFlutterBinding.ensureInitialized();

  late FakeApi api;
  late DateTime now;

  setUp(() {
    api = FakeApi()..roverStatusData = _status();
    now = DateTime(2026, 11, 29, 12);
  });

  group('proxied control availability', () {
    test('the joystick is available when the status carries a control block', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      expect(c.canDrive, isTrue);
      expect(c.needsRoverNetwork, isFalse);
      c.dispose();
    });

    test('control == null means driving needs the rover network', () async {
      api.roverStatusData = _status(control: null);
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      expect(c.canDrive, isFalse);
      expect(c.needsRoverNetwork, isTrue);
      c.driveStart(); // must be a no-op without a control channel
      expect(c.isHeld, isFalse);
      expect(api.roverProxyPaths, isEmpty);
      c.dispose();
    });

    test('three failed proxy polls mark the rover unreachable', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      api.roverProxyUnreachable = true;
      for (var i = 0; i < 3; i++) {
        await c.pollOnce();
      }
      expect(c.controlReachable, isFalse);
      expect(c.canDrive, isFalse);
      c.dispose();
    });
  });

  group('driving', () {
    test('holding sends drive commands and releasing sends /api/v1/rover/stop', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      api.roverProxyPaths.clear();
      api.driveCalls.clear();

      c.driveStart();
      await _settle();
      expect(c.isHeld, isTrue);
      expect(api.roverProxyPaths, ['POST /api/v1/rover/drive']);
      expect(api.driveCalls.single.toJson(), {'throttle': 0.0, 'steer': 0.0});

      now = now.add(const Duration(milliseconds: 150));
      c.driveUpdate(const DriveCommand(0.6, -0.3));
      await _settle();
      expect(api.driveCalls.last.toJson(), {'throttle': 0.6, 'steer': -0.3});

      await c.driveEnd();
      expect(c.isHeld, isFalse);
      expect(api.roverProxyPaths.last, 'POST /api/v1/rover/stop');
      c.dispose();
    });

    test('a burst of stick events is rate limited to ~10 per second', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      api.roverProxyPaths.clear();
      c.driveStart();
      for (var i = 0; i < 50; i++) {
        c.driveUpdate(DriveCommand(0.5, i / 100)); // same instant: all inside one interval
      }
      await _settle();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/drive'), hasLength(1),
          reason: 'only the start command got through');

      now = now.add(const Duration(milliseconds: 120));
      c.driveUpdate(const DriveCommand(0.5, 0.9));
      await _settle();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/drive'), hasLength(2));
      await c.driveEnd();
      c.dispose();
    });

    test('stopNow after a hold sends stop; driveUpdate after release sends nothing', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      c.driveStart();
      await c.stopNow();
      api.roverProxyPaths.clear();
      c.driveUpdate(const DriveCommand(1, 0));
      await _settle();
      expect(api.roverProxyPaths, isEmpty);
      c.dispose();
    });

    test('an explicit STOP (force) is always sent, even when nothing is moving', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      api.roverProxyPaths.clear();
      await c.stopNow(); // idle: nothing to stop
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), isEmpty);
      await c.stopNow(force: true);
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), hasLength(1));
      c.dispose();
    });

    test('leaving the tab (stop) stops a rover that is still driving', () async {
      final c = _controller(api, clock: () => now);
      api.liveDriving = true;
      await c.pollOnce();
      api.roverProxyPaths.clear();
      await c.stop();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), hasLength(1));
      c.dispose();
    });

    test('stop is retried and only reported as failed when every attempt fails', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      c.driveStart();
      api.roverStopFailures = 2;
      api.roverProxyPaths.clear();
      await c.stopNow();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), hasLength(3));
      expect(c.driveError, isFalse);

      c.driveStart();
      api.roverStopFailures = 5;
      api.roverProxyPaths.clear();
      await c.stopNow();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), hasLength(3));
      expect(c.driveError, isTrue);
      c.dispose();
    });

    test('disposing while a stick is held still sends a stop', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      c.driveStart();
      api.roverProxyPaths.clear();
      c.dispose();
      await _settle();
      await _settle();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), hasLength(1));
    });

    test('obstacle stop distance goes to /api/v1/rover/config and needs a control channel', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      api.roverProxyPaths.clear();
      api.obstacleConfigCalls.clear();
      expect(await c.setObstacleStop(35), isTrue);
      expect(c.obstacleStopCm, 35);
      expect(api.roverProxyPaths, ['POST /api/v1/rover/config']);
      expect(api.obstacleConfigCalls, [35]);
      c.dispose();

      final api2 = FakeApi()..roverStatusData = _status(control: null);
      final c2 = _controller(api2, clock: () => now);
      await c2.pollOnce();
      expect(await c2.setObstacleStop(35), isFalse);
      c2.dispose();
    });
  });

  group('obstacle alerts from the rover', () {
    test('two close readings raise danger once and fire the haptic hook once', () async {
      var haptics = 0;
      final c = _controller(api, clock: () => now, onDanger: () => haptics++);
      api.liveDistanceCm = 18;
      await c.pollOnce();
      expect(c.alert.level, isNot(AlertLevel.danger), reason: 'first reading only');
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.danger);
      expect(haptics, 1);
      await c.pollOnce();
      await c.pollOnce();
      expect(haptics, 1, reason: 'no repeat while it stays red');
      c.dispose();
    });

    test('caution, then hysteresis keeps it until 10 cm above the threshold', () async {
      final c = _controller(api, clock: () => now);
      api.liveDistanceCm = 50;
      await c.pollOnce();
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.caution);
      api.liveDistanceCm = 65;
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.caution);
      api.liveDistanceCm = 75;
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.none);
      c.dispose();
    });

    test('no echo (null distance) is clear and flagged for the Details view', () async {
      final c = _controller(api, clock: () => now);
      api.liveDistanceCm = null;
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.none);
      expect(c.alert.noEcho, isTrue);
      c.dispose();
    });

    test('old rover data (age_ms > 3 s) is "unavailable", never "clear"', () async {
      final c = _controller(api, clock: () => now);
      api.liveDistanceCm = 200;
      api.liveAgeMs = 5000;
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.unavailable);
      c.dispose();
    });

    test('silence over 3 s turns a clear reading into unavailable', () async {
      api.roverStatusData = _status(online: false);
      final c = _controller(api, clock: () => now);
      api.liveDistanceCm = 200;
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.none);

      api.roverProxyUnreachable = true;
      now = now.add(const Duration(seconds: 4));
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.unavailable);
      c.dispose();
    });
  });

  group('fallback to the backend when the rover is unreachable', () {
    test('uses the backend distance while the status is fresh', () async {
      api.roverStatusData = _status(distance: 22);
      api.roverProxyUnreachable = true;
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.danger);
      expect(c.alert.distanceCm, 22);
      c.dispose();
    });

    test('an offline rover with no direct link is unavailable', () async {
      api.roverStatusData = _status(online: false, distance: 22);
      api.roverProxyUnreachable = true;
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.unavailable);
      c.dispose();
    });

    test('no control block and an offline rover: unavailable, not clear', () async {
      api.roverStatusData = _status(control: null, online: false);
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.unavailable);
      c.dispose();
    });
  });

  group('switches', () {
    test('toggle sends only the changed switch and shows it optimistically', () async {
      final c = _controller(api, clock: () => now);
      await c.pollOnce();
      expect(c.switchOn('mq5'), isFalse);
      final f = c.toggle('mq5', true);
      expect(c.switchOn('mq5'), isTrue, reason: 'optimistic');
      await f;
      expect(api.switchCalls, [
        {'mq5': true},
      ]);
      c.dispose();
    });
  });
}
