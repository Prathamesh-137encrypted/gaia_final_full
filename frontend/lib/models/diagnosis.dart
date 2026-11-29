import 'display.dart';
import 'json_utils.dart';

enum DiagnosisStatus { processing, completed, failed }

DiagnosisStatus parseDiagnosisStatus(Object? v) {
  switch (asString(v)) {
    case 'completed':
      return DiagnosisStatus.completed;
    case 'failed':
      return DiagnosisStatus.failed;
    default:
      return DiagnosisStatus.processing;
  }
}

class VisualFinding {
  const VisualFinding({
    this.isPlant = true,
    this.plant,
    this.healthStatus = 'uncertain',
    this.diagnosis,
    this.evidence = const [],
    this.severity = 'unknown',
    this.confidence,
    this.imageQuality,
  });
  final bool isPlant;
  final String? plant;
  final String healthStatus; // healthy | unhealthy | uncertain
  final String? diagnosis;
  final List<String> evidence;
  final String severity;
  final double? confidence; // 0..1, rough and uncalibrated
  final String? imageQuality;

  static const maxEvidence = 3;

  factory VisualFinding.fromJson(Object? raw) {
    final j = asMap(raw);
    return VisualFinding(
      isPlant: asBool(j['is_plant'], true),
      plant: asStringOrNull(j['plant']),
      healthStatus: asString(j['health_status'], 'uncertain'),
      diagnosis: asStringOrNull(j['diagnosis']),
      evidence: asStringList(j['evidence']).take(maxEvidence).toList(),
      severity: asString(j['severity'], 'unknown'),
      confidence: asDoubleOrNull(j['confidence'])?.clamp(0.0, 1.0),
      imageQuality: asStringOrNull(j['image_quality']),
    );
  }
}

/// `result` of a completed diagnosis (Agent B response, stored by the backend).
class DiagnosisResult {
  const DiagnosisResult({
    this.status = 'ok',
    this.reason,
    this.display = const DisplayBlock(),
    this.visual = const VisualFinding(),
    this.environmentObservations = const [],
    this.environmentCoverage = const [],
    this.environmentNote,
    this.sources = const [],
    this.details = const ResponseDetails(),
    this.raw = const {},
  });
  final String status;
  final String? reason;
  final DisplayBlock display;
  final VisualFinding visual;
  final List<Observation> environmentObservations;
  final List<CoverageItem> environmentCoverage;
  final String? environmentNote;
  final List<SourceRef> sources;
  final ResponseDetails details;
  final Map<String, dynamic> raw;

  factory DiagnosisResult.fromJson(Object? rawJson) {
    final j = asMap(rawJson);
    final env = asMap(j['environment']);
    final research = asMap(j['research']);
    return DiagnosisResult(
      status: asString(j['status'], 'ok'),
      reason: asStringOrNull(j['reason']),
      display: DisplayBlock.fromJson(j['display']),
      visual: VisualFinding.fromJson(j['visual']),
      environmentObservations:
          asMapList(env['observations']).map(Observation.fromJson).toList(),
      environmentCoverage: asMapList(env['coverage']).map(CoverageItem.fromJson).toList(),
      environmentNote: asStringOrNull(env['note']),
      sources: asMapList(research['sources']).map(SourceRef.fromJson).toList(),
      details: ResponseDetails.fromJson(j['details']),
      raw: j,
    );
  }
}

class Diagnosis {
  const Diagnosis({
    required this.id,
    required this.status,
    this.cropHint,
    this.createdAt,
    this.result,
    this.error,
  });
  final String id;
  final DiagnosisStatus status;
  final String? cropHint;
  final DateTime? createdAt;
  final DiagnosisResult? result;
  final String? error;

  bool get isDone => status != DiagnosisStatus.processing;

  factory Diagnosis.fromJson(Map<String, dynamic> j) => Diagnosis(
        id: asString(j['id']),
        status: parseDiagnosisStatus(j['status']),
        cropHint: asStringOrNull(j['crop_hint']),
        createdAt: asDate(j['created_at']),
        result: j['result'] is Map ? DiagnosisResult.fromJson(j['result']) : null,
        error: asStringOrNull(j['error']),
      );
}
