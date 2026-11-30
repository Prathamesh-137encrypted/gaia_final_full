import 'display.dart';
import 'json_utils.dart';

class Band {
  const Band({required this.key, required this.tone});
  final String key;

  /// ok | warn | bad | info
  final String tone;

  factory Band.fromJson(Object? raw) {
    final j = asMap(raw);
    return Band(key: asString(j['key']), tone: asString(j['tone'], 'info'));
  }
}

class SensorTile {
  const SensorTile({
    required this.sensor,
    required this.value,
    this.unit,
    this.ts,
    this.band,
    this.trend = const [],
  });
  final String sensor;
  final double? value;
  final String? unit;
  final DateTime? ts;
  final Band? band;
  final List<ChartPoint> trend;

  factory SensorTile.fromJson(Map<String, dynamic> j) => SensorTile(
        sensor: asString(j['sensor']),
        value: asDoubleOrNull(j['value']),
        unit: asStringOrNull(j['unit']),
        ts: asDate(j['ts']),
        band: j['band'] == null ? null : Band.fromJson(j['band']),
        trend: asMapList(j['trend']).map(ChartPoint.tryParse).whereType<ChartPoint>().toList(),
      );
}

/// A "today" note: a key plus params, rendered through l10n on the device.
class HomeNote {
  const HomeNote({required this.key, this.params = const {}});
  final String key;
  final Map<String, dynamic> params;
}

class RoverBrief {
  const RoverBrief({
    this.online = false,
    this.lastSeen,
    this.sessionOpen = false,
    this.deviceId,
  });
  final bool online;
  final DateTime? lastSeen;
  final bool sessionOpen;
  final String? deviceId;

  factory RoverBrief.fromJson(Object? raw) {
    final j = asMap(raw);
    return RoverBrief(
      online: asBool(j['online']),
      lastSeen: asDate(j['last_seen']),
      sessionOpen: asBool(j['session_open']),
      deviceId: asStringOrNull(j['device_id']),
    );
  }
}

class HomeData {
  const HomeData({
    this.rover = const RoverBrief(),
    this.tiles = const [],
    this.note,
    this.notes = 0,
    this.diagnoses = 0,
  });
  final RoverBrief rover;
  final List<SensorTile> tiles;
  final HomeNote? note;
  final int notes;
  final int diagnoses;

  static const maxTiles = 5;

  factory HomeData.fromJson(Map<String, dynamic> j) {
    final n = j['note'];
    final counts = asMap(j['counts']);
    return HomeData(
      rover: RoverBrief.fromJson(j['rover']),
      tiles: asMapList(j['tiles'])
          .map(SensorTile.fromJson)
          .where((t) => t.value != null)
          .take(maxTiles)
          .toList(),
      note: n is Map
          ? HomeNote(key: asString(n['key']), params: asMap(n['params']))
          : null,
      notes: asInt(counts['notes']),
      diagnoses: asInt(counts['diagnoses']),
    );
  }
}

class SeriesStats {
  const SeriesStats({this.mean, this.min, this.max, this.count = 0});
  final double? mean;
  final double? min;
  final double? max;
  final int count;
}

class SensorSeries {
  const SensorSeries({
    required this.sensor,
    this.unit,
    this.points = const [],
    this.coverage = const [],
    this.stats = const SeriesStats(),
  });
  final String sensor;
  final String? unit;
  final List<ChartPoint> points;
  final List<CoverageSegment> coverage;
  final SeriesStats stats;

  factory SensorSeries.fromJson(Map<String, dynamic> j) {
    final s = asMap(j['stats']);
    return SensorSeries(
      sensor: asString(j['sensor']),
      unit: asStringOrNull(j['unit']),
      points: asMapList(j['points']).map(ChartPoint.tryParse).whereType<ChartPoint>().toList(),
      coverage: asMapList(j['coverage'])
          .map(CoverageSegment.tryParse)
          .whereType<CoverageSegment>()
          .toList(),
      stats: SeriesStats(
        mean: asDoubleOrNull(s['mean']),
        min: asDoubleOrNull(s['min']),
        max: asDoubleOrNull(s['max']),
        count: asInt(s['count']),
      ),
    );
  }
}

class SwitchState {
  const SwitchState({this.desired = false, this.reported, this.warmingUntil});
  final bool desired;
  final bool? reported;
  final DateTime? warmingUntil;

  /// Seconds left of the MQ heater warm-up (0 when not warming).
  int warmingSeconds([DateTime? now]) {
    final until = warmingUntil;
    if (until == null) return 0;
    final left = until.difference(now ?? DateTime.now()).inSeconds;
    return left > 0 ? left : 0;
  }

  factory SwitchState.fromJson(Object? raw) {
    final j = asMap(raw);
    return SwitchState(
      desired: asBool(j['desired']),
      reported: j['reported'] == null ? null : asBool(j['reported']),
      warmingUntil: asDate(j['warming_until']),
    );
  }
}

/// Availability of rover driving control through the authenticated Backend proxy.
/// Flutter never receives `X-Control-Key` or direct rover URLs.
class ControlInfo {
  const ControlInfo({this.available = true, this.via = 'backend'});
  final bool available;
  final String via;

  static ControlInfo? tryParse(Object? raw) {
    if (raw is! Map) return null;
    final j = asMap(raw);
    if (!asBool(j['available'])) return null;
    return ControlInfo(available: true, via: asString(j['via'], 'backend'));
  }

  @override
  bool operator ==(Object other) =>
      other is ControlInfo && other.available == available && other.via == via;

  @override
  int get hashCode => Object.hash(available, via);
}

class RoverStatus {
  const RoverStatus({
    this.online = false,
    this.lastSeen,
    this.deviceId,
    this.sessionOpen = false,
    this.switches = const {},
    this.lastValues = const {},
    this.distanceCm,
    this.obstacle = false,
    this.driving = false,
    this.control,
  });
  final bool online;
  final DateTime? lastSeen;
  final String? deviceId;
  final bool sessionOpen;
  final Map<String, SwitchState> switches;
  final Map<String, double> lastValues;
  final double? distanceCm;
  final bool obstacle;
  final bool driving;

  /// Null means "driving needs the phone on the rover's network".
  final ControlInfo? control;

  bool get hasDevice => deviceId != null && deviceId!.isNotEmpty;

  factory RoverStatus.fromJson(Map<String, dynamic> j) {
    final sw = asMap(j['switches']);
    final values = <String, double>{};
    asMap(j['last_values']).forEach((k, v) {
      final d = asDoubleOrNull(v);
      if (d != null) values[k] = d;
    });
    return RoverStatus(
      online: asBool(j['online']),
      lastSeen: asDate(j['last_seen']),
      deviceId: asStringOrNull(j['device_id']),
      sessionOpen: asBool(asMap(j['session'])['open'], j['session'] != null),
      switches: {for (final e in sw.entries) e.key: SwitchState.fromJson(e.value)},
      lastValues: values,
      distanceCm: asDoubleOrNull(j['distance_cm']),
      obstacle: asBool(j['obstacle']),
      driving: asBool(j['driving']),
      control: ControlInfo.tryParse(j['control']),
    );
  }
}

enum CaptureStatus { pending, ready, expired }

CaptureStatus parseCaptureStatus(Object? v) {
  switch (asString(v)) {
    case 'ready':
      return CaptureStatus.ready;
    case 'expired':
      return CaptureStatus.expired;
    default:
      return CaptureStatus.pending;
  }
}
