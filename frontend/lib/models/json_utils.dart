/// Tolerant JSON readers: the backend/agents may omit or null any optional field.
Map<String, dynamic> asMap(Object? v) =>
    v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};

List<dynamic> asList(Object? v) => v is List ? v : const <dynamic>[];

List<Map<String, dynamic>> asMapList(Object? v) =>
    asList(v).whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();

String? asStringOrNull(Object? v) {
  if (v == null) return null;
  final s = v.toString();
  return s.isEmpty ? null : s;
}

String asString(Object? v, [String fallback = '']) => asStringOrNull(v) ?? fallback;

List<String> asStringList(Object? v) =>
    asList(v).map((e) => e?.toString() ?? '').where((e) => e.isNotEmpty).toList();

double? asDoubleOrNull(Object? v) {
  if (v is num) return v.toDouble();
  if (v is String) return double.tryParse(v);
  return null;
}

int? asIntOrNull(Object? v) {
  if (v is int) return v;
  if (v is num) return v.toInt();
  if (v is String) return int.tryParse(v);
  return null;
}

int asInt(Object? v, [int fallback = 0]) => asIntOrNull(v) ?? fallback;

bool asBool(Object? v, [bool fallback = false]) {
  if (v is bool) return v;
  if (v is num) return v != 0;
  if (v is String) return v.toLowerCase() == 'true';
  return fallback;
}

DateTime? asDate(Object? v) {
  if (v is! String || v.isEmpty) return null;
  return DateTime.tryParse(v)?.toLocal();
}
