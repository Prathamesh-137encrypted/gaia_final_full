import 'json_utils.dart';

/// Coverage statuses from the contract (section 2).
enum CoverageStatus { recorded, off, noReading, offline, unknown }

CoverageStatus parseCoverageStatus(Object? v) {
  switch (asString(v)) {
    case 'recorded':
      return CoverageStatus.recorded;
    case 'off':
      return CoverageStatus.off;
    case 'no_reading':
      return CoverageStatus.noReading;
    case 'offline':
      return CoverageStatus.offline;
    default:
      return CoverageStatus.unknown;
  }
}

class ChartPoint {
  const ChartPoint({required this.t, required this.v, this.min, this.max});
  final DateTime t;
  final double v;
  final double? min;
  final double? max;

  static ChartPoint? tryParse(Map<String, dynamic> j) {
    final t = asDate(j['t']);
    final v = asDoubleOrNull(j['v'] ?? j['mean']);
    if (t == null || v == null) return null;
    return ChartPoint(
      t: t,
      v: v,
      min: asDoubleOrNull(j['min']),
      max: asDoubleOrNull(j['max']),
    );
  }
}

class CoverageSegment {
  const CoverageSegment({required this.start, required this.end, required this.status});
  final DateTime start;
  final DateTime end;
  final CoverageStatus status;

  static CoverageSegment? tryParse(Map<String, dynamic> j) {
    final s = asDate(j['start']);
    final e = asDate(j['end']);
    if (s == null || e == null) return null;
    return CoverageSegment(start: s, end: e, status: parseCoverageStatus(j['status']));
  }
}

enum ChartType { line, bar, coverage, gauge }

ChartType parseChartType(Object? v) {
  switch (asString(v)) {
    case 'bar':
      return ChartType.bar;
    case 'coverage':
      return ChartType.coverage;
    case 'gauge':
      return ChartType.gauge;
    default:
      return ChartType.line;
  }
}

/// Chart spec from the agents: the data is attached by code, the UI only draws it.
class ChartSpec {
  const ChartSpec({
    required this.id,
    required this.type,
    required this.title,
    this.sensor,
    this.unit,
    this.sourceCall,
    this.points = const [],
    this.segments = const [],
    this.value,
    this.bandLabel,
    this.rangeMin,
    this.rangeMax,
  });

  final String id;
  final ChartType type;
  final String title;
  final String? sensor;
  final String? unit;
  final String? sourceCall;
  final List<ChartPoint> points;
  final List<CoverageSegment> segments;
  final double? value;
  final String? bandLabel;
  final double? rangeMin;
  final double? rangeMax;

  bool get hasData => switch (type) {
        ChartType.line || ChartType.bar => points.isNotEmpty,
        ChartType.coverage => segments.isNotEmpty,
        ChartType.gauge => value != null,
      };

  factory ChartSpec.fromJson(Map<String, dynamic> j) {
    // `band` may be a plain label or {label, min/max or lo/hi}.
    String? bandLabel;
    double? rMin;
    double? rMax;
    final band = j['band'];
    if (band is Map) {
      final b = asMap(band);
      bandLabel = asStringOrNull(b['label']);
      rMin = asDoubleOrNull(b['min'] ?? b['lo']);
      rMax = asDoubleOrNull(b['max'] ?? b['hi']);
    } else if (band != null) {
      bandLabel = asStringOrNull(band);
    }
    final range = asMap(j['range']);
    rMin ??= asDoubleOrNull(range['min']);
    rMax ??= asDoubleOrNull(range['max']);
    return ChartSpec(
      id: asString(j['id']),
      type: parseChartType(j['type']),
      title: asString(j['title']),
      sensor: asStringOrNull(j['sensor']),
      unit: asStringOrNull(j['unit']),
      sourceCall: asStringOrNull(j['source_call']),
      points: asMapList(j['points']).map(ChartPoint.tryParse).whereType<ChartPoint>().toList(),
      segments:
          asMapList(j['segments']).map(CoverageSegment.tryParse).whereType<CoverageSegment>().toList(),
      value: asDoubleOrNull(j['value']),
      bandLabel: bandLabel,
      rangeMin: rMin,
      rangeMax: rMax,
    );
  }
}

/// What the user sees by default: a headline, up to 3 notes, up to 2 charts, badges, one short advice.
class DisplayBlock {
  const DisplayBlock({
    this.headline = '',
    this.notes = const [],
    this.charts = const [],
    this.badges = const [],
    this.advice,
    this.followUps = const [],
  });

  static const maxNotes = 3;
  static const maxCharts = 2;
  static const maxFollowUps = 2;

  final String headline;
  final List<String> notes;
  final List<ChartSpec> charts;
  final List<String> badges;
  final String? advice;
  final List<String> followUps;

  bool get isEmpty => headline.isEmpty && notes.isEmpty && charts.isEmpty && advice == null;

  factory DisplayBlock.fromJson(Object? raw) {
    final j = asMap(raw);
    return DisplayBlock(
      headline: asString(j['headline']),
      notes: asStringList(j['notes']).take(maxNotes).toList(),
      charts: asMapList(j['charts'])
          .map(ChartSpec.fromJson)
          .where((c) => c.hasData)
          .take(maxCharts)
          .toList(),
      badges: asStringList(j['badges']),
      advice: asStringOrNull(j['advice']),
      followUps: asStringList(j['follow_ups']).take(maxFollowUps).toList(),
    );
  }
}

class Observation {
  const Observation({
    required this.id,
    required this.sensor,
    required this.stat,
    this.value,
    this.unit,
    this.count,
    this.basis,
    this.start,
    this.end,
  });
  final String id;
  final String sensor;
  final String stat;
  final double? value;
  final String? unit;
  final int? count;
  final String? basis;
  final DateTime? start;
  final DateTime? end;

  factory Observation.fromJson(Map<String, dynamic> j) => Observation(
        id: asString(j['id']),
        sensor: asString(j['sensor']),
        stat: asString(j['stat']),
        value: asDoubleOrNull(j['value']),
        unit: asStringOrNull(j['unit']),
        count: asIntOrNull(j['count']),
        basis: asStringOrNull(j['basis']),
        start: asDate(j['start']),
        end: asDate(j['end']),
      );
}

class CoverageItem {
  const CoverageItem({
    required this.sensor,
    required this.status,
    this.start,
    this.end,
    this.readings,
    this.expected,
  });
  final String sensor;
  final CoverageStatus status;
  final DateTime? start;
  final DateTime? end;
  final int? readings;
  final int? expected;

  factory CoverageItem.fromJson(Map<String, dynamic> j) => CoverageItem(
        sensor: asString(j['sensor']),
        status: parseCoverageStatus(j['status']),
        start: asDate(j['start']),
        end: asDate(j['end']),
        readings: asIntOrNull(j['readings']),
        expected: asIntOrNull(j['expected']),
      );
}

class SourceRef {
  const SourceRef({
    required this.id,
    required this.kind,
    required this.title,
    this.url,
    this.domain,
    this.asOf,
  });
  final String id;
  final String kind;
  final String title;
  final String? url;
  final String? domain;
  final String? asOf;

  factory SourceRef.fromJson(Map<String, dynamic> j) => SourceRef(
        id: asString(j['id']),
        kind: asString(j['kind']),
        title: asString(j['title']),
        url: asStringOrNull(j['url']),
        domain: asStringOrNull(j['domain']),
        asOf: asStringOrNull(j['as_of']),
      );
}

class TraceStep {
  const TraceStep({
    required this.callId,
    required this.tool,
    required this.status,
    this.ms,
    this.summary,
    this.args = const {},
  });
  final String callId;
  final String tool;
  final String status;
  final int? ms;
  final String? summary;
  final Map<String, dynamic> args;

  factory TraceStep.fromJson(Map<String, dynamic> j) => TraceStep(
        callId: asString(j['call_id']),
        tool: asString(j['tool']),
        status: asString(j['status']),
        ms: asIntOrNull(j['ms']),
        summary: asStringOrNull(j['summary']),
        args: asMap(j['args']),
      );
}

/// Verbose data that lives behind the Details button.
class ResponseDetails {
  const ResponseDetails({
    this.trace = const [],
    this.providerName,
    this.providerModel,
    this.fallbackUsed = false,
    this.fallbackReason,
    this.plannerGroups = const [],
    this.translation = const {},
    this.latencyMs,
    this.warnings = const [],
    this.englishMessage,
    this.englishAnswer,
  });
  final List<TraceStep> trace;
  final String? providerName;
  final String? providerModel;
  final bool fallbackUsed;
  final String? fallbackReason;
  final List<String> plannerGroups;
  final Map<String, dynamic> translation;
  final int? latencyMs;
  final List<String> warnings;
  final String? englishMessage;
  final String? englishAnswer;

  factory ResponseDetails.fromJson(Object? raw) {
    final j = asMap(raw);
    final provider = asMap(j['provider']);
    return ResponseDetails(
      trace: asMapList(j['trace']).map(TraceStep.fromJson).toList(),
      providerName: asStringOrNull(provider['name']),
      providerModel: asStringOrNull(provider['model']),
      fallbackUsed: asBool(provider['fallback_used']),
      fallbackReason: asStringOrNull(provider['reason']),
      plannerGroups: asStringList(asMap(j['planner'])['groups']),
      translation: asMap(j['translation']),
      latencyMs: asIntOrNull(j['latency_ms']),
      warnings: asStringList(j['warnings']),
      englishMessage: asStringOrNull(j['english_message']),
      englishAnswer: asStringOrNull(j['english_answer']),
    );
  }
}

/// Normalised Agent A response (as returned by backend `/chat`).
class AgentResponse {
  const AgentResponse({
    required this.status,
    this.reason,
    this.display = const DisplayBlock(),
    this.observations = const [],
    this.coverage = const [],
    this.sources = const [],
    this.answerText = '',
    this.details = const ResponseDetails(),
    this.sessionId,
    this.messageId,
    this.raw = const {},
  });

  final String status; // ok | partial | unavailable | error
  final String? reason;
  final DisplayBlock display;
  final List<Observation> observations;
  final List<CoverageItem> coverage;
  final List<SourceRef> sources;
  final String answerText;
  final ResponseDetails details;
  final String? sessionId;
  final String? messageId;
  final Map<String, dynamic> raw;

  bool get isUnavailable => status == 'unavailable' || status == 'error';
  bool get isPartial => status == 'partial';

  factory AgentResponse.fromJson(Map<String, dynamic> j) => AgentResponse(
        status: asString(j['status'], 'ok'),
        reason: asStringOrNull(j['reason']),
        display: DisplayBlock.fromJson(j['display']),
        observations: asMapList(j['observations']).map(Observation.fromJson).toList(),
        coverage: asMapList(j['coverage']).map(CoverageItem.fromJson).toList(),
        sources: asMapList(j['sources']).map(SourceRef.fromJson).toList(),
        answerText: asString(j['answer_text']),
        details: ResponseDetails.fromJson(j['details']),
        sessionId: asStringOrNull(j['session_id']),
        messageId: asStringOrNull(j['message_id']),
        raw: j,
      );
}
