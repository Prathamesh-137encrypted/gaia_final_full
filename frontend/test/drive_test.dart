import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/joystick_mixer.dart';

void main() {
  group('mixJoystick', () {
    test('centre and inside the dead zone is a full stop', () {
      expect(mixJoystick(0, 0), DriveCommand.stop);
      expect(mixJoystick(0.05, -0.05), DriveCommand.stop);
      expect(DriveCommand.stop.isStop, isTrue);
    });

    test('up is forward, down is reverse, right steers positive', () {
      final fwd = mixJoystick(0, 1);
      expect(fwd.throttle, 1.0);
      expect(fwd.steer, 0.0);

      final back = mixJoystick(0, -1);
      expect(back.throttle, -1.0);

      final right = mixJoystick(1, 0);
      expect(right.steer, 1.0);
      expect(right.throttle, 0.0);

      final left = mixJoystick(-1, 0);
      expect(left.steer, -1.0);
    });

    test('values beyond the stick radius are clamped to [-1, 1]', () {
      final c = mixJoystick(3, 4); // magnitude 5, far outside the circle
      expect(c.throttle.abs(), lessThanOrEqualTo(1.0));
      expect(c.steer.abs(), lessThanOrEqualTo(1.0));
      // Direction is preserved: 3:4 ratio.
      expect(c.throttle / c.steer, closeTo(4 / 3, 0.05));
    });

    test('motion starts smoothly after the dead zone and grows monotonically', () {
      final small = mixJoystick(0, 0.15).throttle;
      final mid = mixJoystick(0, 0.5).throttle;
      final big = mixJoystick(0, 0.9).throttle;
      expect(small, greaterThan(0));
      expect(small, lessThan(mid));
      expect(mid, lessThan(big));
      expect(small, lessThan(0.15)); // rescaled, not a hard jump
    });

    test('values are rounded to two decimals and never negative zero', () {
      final c = mixJoystick(0.3333333, 0.7777777);
      expect((c.throttle * 100).roundToDouble(), c.throttle * 100);
      expect((c.steer * 100).roundToDouble(), c.steer * 100);
      final z = mixJoystick(0.0001, -0.0001);
      expect(z.throttle.isNegative, isFalse);
    });

    test('toJson uses the contract keys', () {
      expect(const DriveCommand(0.5, -0.25).toJson(), {'throttle': 0.5, 'steer': -0.25});
    });

    test('NaN input stops the rover instead of driving it', () {
      expect(mixJoystick(double.nan, 1), DriveCommand.stop);
    });
  });

  group('RateLimiter', () {
    final t0 = DateTime(2026, 1, 1, 12);

    test('first call passes, calls inside the interval are dropped', () {
      final r = RateLimiter(const Duration(milliseconds: 100));
      expect(r.tryAcquire(t0), isTrue);
      expect(r.tryAcquire(t0.add(const Duration(milliseconds: 30))), isFalse);
      expect(r.tryAcquire(t0.add(const Duration(milliseconds: 99))), isFalse);
      expect(r.tryAcquire(t0.add(const Duration(milliseconds: 100))), isTrue);
    });

    test('a 60 Hz event stream is throttled to about 10 sends per second', () {
      final r = RateLimiter(const Duration(milliseconds: 100));
      var sent = 0;
      for (var i = 0; i < 60; i++) {
        if (r.tryAcquire(t0.add(Duration(microseconds: i * 16667)))) sent++;
      }
      expect(sent, inInclusiveRange(9, 11));
    });

    test('reset lets the next call through immediately', () {
      final r = RateLimiter(const Duration(seconds: 1));
      expect(r.tryAcquire(t0), isTrue);
      expect(r.tryAcquire(t0), isFalse);
      r.reset();
      expect(r.tryAcquire(t0), isTrue);
    });
  });
}
