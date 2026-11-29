import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/obstacle_alert.dart';

void main() {
  group('rawTier', () {
    test('>= 60 cm none, 30-60 caution, < 30 danger', () {
      expect(rawTier(120), AlertLevel.none);
      expect(rawTier(60), AlertLevel.none);
      expect(rawTier(59.9), AlertLevel.caution);
      expect(rawTier(30), AlertLevel.caution);
      expect(rawTier(29.9), AlertLevel.danger);
      expect(rawTier(0), AlertLevel.danger);
    });

    test('no echo (null) is clear', () {
      expect(rawTier(null), AlertLevel.none);
    });
  });

  group('ObstacleAlertTracker hysteresis', () {
    test('raises only after two consecutive readings', () {
      final t = ObstacleAlertTracker();
      expect(t.update(50), AlertLevel.none, reason: 'one caution reading is not enough');
      expect(t.update(50), AlertLevel.caution);
    });

    test('a single noisy reading does not raise, and resets the streak', () {
      final t = ObstacleAlertTracker();
      expect(t.update(40), AlertLevel.none);
      expect(t.update(100), AlertLevel.none); // streak broken
      expect(t.update(40), AlertLevel.none);
      expect(t.update(40), AlertLevel.caution);
    });

    test('danger needs two consecutive readings below 30', () {
      final t = ObstacleAlertTracker();
      expect(t.update(20), AlertLevel.none);
      expect(t.update(20), AlertLevel.danger);
    });

    test('a caution reading followed by a danger reading raises to caution first', () {
      final t = ObstacleAlertTracker();
      t.update(50);
      // streak of two worse-than-none readings: the least severe tier seen (caution) wins
      expect(t.update(20), AlertLevel.caution);
      expect(t.update(20), AlertLevel.danger);
    });

    test('caution clears only when 10 cm above the 60 cm threshold', () {
      final t = ObstacleAlertTracker()..update(50)..update(50);
      expect(t.level, AlertLevel.caution);
      expect(t.update(61), AlertLevel.caution);
      expect(t.update(69), AlertLevel.caution);
      expect(t.update(70), AlertLevel.none);
    });

    test('danger drops to caution only at 40 cm or more, to none at 70 cm or more', () {
      final t = ObstacleAlertTracker()..update(10)..update(10);
      expect(t.level, AlertLevel.danger);
      expect(t.update(35), AlertLevel.danger);
      expect(t.update(39), AlertLevel.danger);
      expect(t.update(40), AlertLevel.caution);
      expect(t.update(55), AlertLevel.caution);

      final t2 = ObstacleAlertTracker()..update(10)..update(10);
      expect(t2.update(90), AlertLevel.none);
    });

    test('a jitter around the threshold does not flap', () {
      final t = ObstacleAlertTracker()..update(55)..update(55);
      final seen = <AlertLevel>[];
      for (final cm in [62, 58, 63, 57, 65, 59]) {
        seen.add(t.update(cm.toDouble()));
      }
      expect(seen.toSet(), {AlertLevel.caution});
    });

    test('no echo clears immediately (nothing in range)', () {
      final t = ObstacleAlertTracker()..update(10)..update(10);
      expect(t.level, AlertLevel.danger);
      expect(t.update(null), AlertLevel.none);
    });

    test('reset returns to none', () {
      final t = ObstacleAlertTracker()..update(10)..update(10);
      t.reset();
      expect(t.level, AlertLevel.none);
    });
  });

  group('stale data', () {
    final now = DateTime(2026, 1, 1, 12);

    test('missing receive time is stale', () {
      expect(isAlertDataStale(receivedAt: null, now: now), isTrue);
    });

    test('fresh within 3 s, stale after', () {
      expect(
        isAlertDataStale(receivedAt: now.subtract(const Duration(seconds: 2)), now: now),
        isFalse,
      );
      expect(
        isAlertDataStale(receivedAt: now.subtract(const Duration(seconds: 3, milliseconds: 1)), now: now),
        isTrue,
      );
    });

    test("the rover's own age_ms also counts", () {
      expect(
        isAlertDataStale(receivedAt: now, now: now, ageMs: 4200),
        isTrue,
        reason: 'the phone just polled, but the rover reading itself is old',
      );
      expect(isAlertDataStale(receivedAt: now, now: now, ageMs: 120), isFalse);
    });

    test('resolveAlert reports unavailable (never "clear") for stale data', () {
      final tracker = ObstacleAlertTracker();
      final alert = resolveAlert(
        tracker: tracker,
        distanceCm: 200,
        receivedAt: now.subtract(const Duration(seconds: 10)),
        now: now,
      );
      expect(alert.level, AlertLevel.unavailable);
      expect(alert.isUnavailable, isTrue);
    });

    test('resolveAlert applies the tracker for fresh data and flags no echo', () {
      final tracker = ObstacleAlertTracker();
      ObstacleAlert a() => resolveAlert(
            tracker: tracker,
            distanceCm: 20,
            receivedAt: now,
            now: now,
            ageMs: 100,
          );
      expect(a().level, AlertLevel.none);
      expect(a().level, AlertLevel.danger);
      expect(a().distanceCm, 20);

      final echo = resolveAlert(
        tracker: tracker,
        distanceCm: null,
        receivedAt: now,
        now: now,
      );
      expect(echo.level, AlertLevel.none);
      expect(echo.noEcho, isTrue);
    });
  });
}
