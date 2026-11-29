import 'dart:math' as math;

/// One drive command in the contract's joystick form: both values in [-1, 1].
class DriveCommand {
  const DriveCommand(this.throttle, this.steer);

  final double throttle;
  final double steer;

  static const stop = DriveCommand(0, 0);

  bool get isStop => throttle == 0 && steer == 0;

  Map<String, double> toJson() => {'throttle': throttle, 'steer': steer};

  @override
  bool operator ==(Object other) =>
      other is DriveCommand && other.throttle == throttle && other.steer == steer;

  @override
  int get hashCode => Object.hash(throttle, steer);

  @override
  String toString() => 'DriveCommand($throttle, $steer)';
}

/// Maps a stick position to a command.
///
/// [dx] is right-positive and [dy] is up-positive, each already normalised to the stick radius.
/// Positions outside the unit circle are clamped to its edge; inside [deadZone] the result is a
/// full stop; outside it the range is rescaled so motion starts smoothly from zero.
DriveCommand mixJoystick(double dx, double dy, {double deadZone = 0.1}) {
  final magnitude = math.sqrt(dx * dx + dy * dy);
  if (magnitude.isNaN || magnitude < deadZone) return DriveCommand.stop;
  final clamped = math.min(magnitude, 1.0);
  final scale = ((clamped - deadZone) / (1 - deadZone)) / magnitude;
  double r(double v) => (v * scale * 100).round() / 100;
  final throttle = r(dy).clamp(-1.0, 1.0).toDouble();
  final steer = r(dx).clamp(-1.0, 1.0).toDouble();
  // Avoid negative zero in JSON.
  return DriveCommand(throttle == 0 ? 0.0 : throttle, steer == 0 ? 0.0 : steer);
}

/// Allows at most one send per [minInterval]; the caller passes the clock for testability.
class RateLimiter {
  RateLimiter(this.minInterval);

  final Duration minInterval;
  DateTime? _last;

  bool tryAcquire(DateTime now) {
    final last = _last;
    if (last == null || now.difference(last) >= minInterval) {
      _last = now;
      return true;
    }
    return false;
  }

  void reset() => _last = null;
}
