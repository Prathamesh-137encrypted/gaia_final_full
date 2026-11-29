import 'package:intl/intl.dart';

/// Number formatting seam. Digits stay ASCII for now (tools and the database always use ASCII);
/// native-script digits can be added here later without touching any screen.
String formatNumber(num value, {int decimals = 0, String? locale}) {
  final fixed = value.toStringAsFixed(decimals);
  // "40.0" -> "40" only when decimals were not requested explicitly.
  return decimals == 0 ? fixed : fixed;
}

/// Compact value + unit text (units like °C and % attach without a space).
String formatValue(num value, String? unit, {int decimals = 0}) {
  final n = formatNumber(value, decimals: decimals);
  if (unit == null || unit.isEmpty) return n;
  const tight = {'%', '°C'};
  return tight.contains(unit) ? '$n$unit' : '$n $unit';
}

/// Decimals to show for each stored sensor key.
int sensorDecimals(String sensor) => switch (sensor) {
      'temperature' => 1,
      'humidity' => 0,
      'soil_moisture' => 1,
      _ => 0,
    };

String formatTime(DateTime t, String locale) {
  try {
    final now = DateTime.now();
    final sameDay = now.year == t.year && now.month == t.month && now.day == t.day;
    return sameDay
        ? DateFormat.Hm(locale).format(t)
        : DateFormat('d MMM, HH:mm', locale).format(t);
  } catch (_) {
    final hh = t.hour.toString().padLeft(2, '0');
    final mm = t.minute.toString().padLeft(2, '0');
    return '$hh:$mm';
  }
}

String formatDay(DateTime t, String locale) {
  try {
    return DateFormat('d MMM', locale).format(t);
  } catch (_) {
    return '${t.day}/${t.month}';
  }
}
