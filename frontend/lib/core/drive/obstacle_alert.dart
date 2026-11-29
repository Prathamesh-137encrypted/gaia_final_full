/// Obstacle alert logic as pure functions/classes (no Flutter, no timers) so it can be tested.
///
/// Tiers: >= 60 cm none, 30..60 cm caution (amber), < 30 cm danger (red).
/// Hysteresis: a worse tier is raised after [ObstacleAlertTracker.raiseAfter] consecutive readings,
/// and a tier is cleared only once the distance is [ObstacleAlertTracker.hysteresisCm] above its
/// threshold. No echo (null distance) means nothing in range and clears immediately.
/// Stale data is its own state: silence must never imply "safe".
enum AlertLevel { none, caution, danger, unavailable }

const double clearThresholdCm = 60;
const double dangerThresholdCm = 30;
const Duration staleAfter = Duration(seconds: 3);

AlertLevel rawTier(double? distanceCm) {
  if (distanceCm == null) return AlertLevel.none;
  if (distanceCm < dangerThresholdCm) return AlertLevel.danger;
  if (distanceCm < clearThresholdCm) return AlertLevel.caution;
  return AlertLevel.none;
}

/// True when the reading is older than [limit] (by local receive time or the rover's own age).
bool isAlertDataStale({
  required DateTime? receivedAt,
  required DateTime now,
  int? ageMs,
  Duration limit = staleAfter,
}) {
  if (receivedAt == null) return true;
  if (now.difference(receivedAt) > limit) return true;
  if (ageMs != null && ageMs > limit.inMilliseconds) return true;
  return false;
}

class ObstacleAlertTracker {
  static const int raiseAfter = 2;
  static const double hysteresisCm = 10;

  AlertLevel _level = AlertLevel.none;
  int _streak = 0;
  int _streakMin = 0;

  AlertLevel get level => _level;

  void reset() {
    _level = AlertLevel.none;
    _streak = 0;
    _streakMin = 0;
  }

  /// Feeds one fresh distance reading and returns the (possibly updated) level.
  AlertLevel update(double? distanceCm) {
    if (distanceCm == null) {
      _level = AlertLevel.none;
      _streak = 0;
      return _level;
    }
    final raw = rawTier(distanceCm);
    if (raw.index > _level.index) {
      // Worse than what we show: raise only after consecutive confirmations,
      // to the least severe tier seen in the streak.
      _streakMin = _streak == 0 ? raw.index : (raw.index < _streakMin ? raw.index : _streakMin);
      _streak++;
      if (_streak >= raiseAfter) {
        _level = AlertLevel.values[_streakMin];
        // The reading that completed the streak may already be in a worse tier than the one
        // we just raised to; keep it as the start of the next streak so danger isn't delayed.
        if (raw.index > _level.index) {
          _streak = 1;
          _streakMin = raw.index;
        } else {
          _streak = 0;
        }
      }
    } else {
      _streak = 0;
      if (_level == AlertLevel.danger && distanceCm >= dangerThresholdCm + hysteresisCm) {
        _level = distanceCm >= clearThresholdCm + hysteresisCm
            ? AlertLevel.none
            : AlertLevel.caution;
      } else if (_level == AlertLevel.caution && distanceCm >= clearThresholdCm + hysteresisCm) {
        _level = AlertLevel.none;
      }
    }
    return _level;
  }
}

/// What the UI shows for one moment in time.
class ObstacleAlert {
  const ObstacleAlert({
    required this.level,
    this.distanceCm,
    this.noEcho = false,
  });

  final AlertLevel level;
  final double? distanceCm;
  final bool noEcho;

  bool get isUnavailable => level == AlertLevel.unavailable;

  static const unavailable = ObstacleAlert(level: AlertLevel.unavailable);
}

/// Combines the tracker with the staleness rule.
ObstacleAlert resolveAlert({
  required ObstacleAlertTracker tracker,
  required double? distanceCm,
  required DateTime? receivedAt,
  required DateTime now,
  int? ageMs,
}) {
  if (isAlertDataStale(receivedAt: receivedAt, now: now, ageMs: ageMs)) {
    return ObstacleAlert.unavailable;
  }
  final level = tracker.update(distanceCm);
  return ObstacleAlert(level: level, distanceCm: distanceCm, noEcho: distanceCm == null);
}
