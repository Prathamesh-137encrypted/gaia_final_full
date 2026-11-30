import '../models/json_utils.dart';

/// Result of `GET /api/v1/rover/state` (proxied from the ESP32 by the Backend).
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
