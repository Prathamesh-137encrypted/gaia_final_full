import 'package:flutter/material.dart';

import '../l10n/app_localizations.dart';
import '../models/account.dart';
import '../models/display.dart';
import '../models/farm_data.dart';
import 'format.dart';

/// Maps machine keys from the backend/agents to localized text. Unknown keys fall back to a
/// readable form of the key instead of crashing.
extension L10nLookups on AppL10n {
  String sensorName(String key) => switch (key) {
        'temperature' => sensorTemperature,
        'humidity' => sensorHumidity,
        'soil_moisture' => sensorSoilMoisture,
        'soil_moisture_adc' => sensorSoilMoistureAdc,
        'mq5' => sensorMq5,
        'mq6' => sensorMq6,
        _ => key.replaceAll('_', ' '),
      };

  /// Short gas names used inside sentences ("MQ5").
  String sensorShort(String key) => switch (key) {
        'mq5' => 'MQ5',
        'mq6' => 'MQ6',
        _ => sensorName(key),
      };

  String bandName(String? key) {
    switch ((key ?? '').toLowerCase().replaceAll(' ', '_').replaceAll('-', '_')) {
      case 'cold':
        return bandCold;
      case 'cool':
        return bandCool;
      case 'comfortable':
        return bandComfortable;
      case 'hot':
        return bandHot;
      case 'very_hot':
        return bandVeryHot;
      case 'very_dry_air':
        return bandVeryDryAir;
      case 'moderate':
        return bandModerate;
      case 'humid':
        return bandHumid;
      case 'very_humid':
        return bandVeryHumid;
      case 'dry':
        return bandDry;
      case 'adequate':
        return bandAdequate;
      case 'moist':
        return bandMoist;
      case 'saturated':
        return bandSaturated;
      case 'baseline':
        return bandBaseline;
      case 'elevated':
        return bandElevated;
      case 'high':
        return bandHigh;
      default:
        return bandUnknown;
    }
  }

  String coverageLabel(CoverageStatus s) => switch (s) {
        CoverageStatus.recorded => coverageRecorded,
        CoverageStatus.off => coverageOff,
        CoverageStatus.noReading => coverageNoReading,
        CoverageStatus.offline => coverageOffline,
        CoverageStatus.unknown => coverageUnknown,
      };

  String badgeLabel(String key) => switch (key) {
        'farm_data' => badgeFarmData,
        'knowledge' => badgeKnowledge,
        'web' => badgeWeb,
        'policy' => badgePolicy,
        'weather' => badgeWeather,
        'shops' => badgeShops,
        'general' => badgeGeneral,
        'partial' => badgePartial,
        'translated' => badgeTranslated,
        'cloud_fallback' => badgeCloudFallback,
        'ai_vision' => badgeAiVision,
        _ => key.replaceAll('_', ' '),
      };

  String stageLabel(String? name) => switch (name) {
        'translating' => stageTranslating,
        'planning' => stagePlanning,
        'querying' => stageQuerying,
        'searching' => stageSearching,
        'writing' => stageWriting,
        _ => loading,
      };

  String requestStatusLabel(RequestStatus s) => switch (s) {
        RequestStatus.pending => statusPending,
        RequestStatus.sent => statusSent,
        RequestStatus.verified => statusVerified,
        RequestStatus.rejected => statusRejected,
        RequestStatus.expired => statusExpired,
      };

  String healthLabel(String s) => switch (s) {
        'healthy' => healthHealthy,
        'unhealthy' => healthUnhealthy,
        _ => healthUncertain,
      };

  String severityName(String s) => switch (s) {
        'low' => severityLow,
        'moderate' => severityModerate,
        'high' => severityHigh,
        _ => severityUnknown,
      };

  /// Renders a Home "today" note from its key + params; null for unknown keys (hidden).
  String? noteText(HomeNote? note) {
    if (note == null) return null;
    String num_(Object? v, int decimals) {
      final d = v is num ? v : double.tryParse('$v');
      return d == null ? '—' : formatNumber(d, decimals: decimals);
    }

    final sensor = '${note.params['sensor'] ?? ''}';
    return switch (note.key) {
      // 'no_recent_data' is what the backend emits when a rover is registered but has sent nothing for 24 h
      'rover_idle' || 'no_recent_data' => noteRoverIdle,
      'no_data_today' => noteNoDataToday,
      'soil_dry' => noteSoilDry(num_(note.params['value'], 0)),
      'soil_saturated' => noteSoilSaturated(num_(note.params['value'], 0)),
      'humidity_high' => noteHumidityHigh(num_(note.params['value'], 0)),
      // 'gas_high' is the key the backend emits for a gas index in the "high" band
      'gas_elevated' || 'gas_high' => noteGasElevated(sensorShort(sensor), num_(note.params['value'], 0)),
      'heat' => noteHeat(num_(note.params['value'], 0)),
      'all_good' => noteAllGood,
      'session_running' => noteSessionRunning,
      _ => null,
    };
  }
}

/// Icon and tint for each stored sensor.
({IconData icon, Color color}) sensorVisual(String sensor) => switch (sensor) {
      'temperature' => (icon: Icons.thermostat_rounded, color: const Color(0xFFD1623A)),
      'humidity' => (icon: Icons.water_drop_rounded, color: const Color(0xFF2F8FC4)),
      'soil_moisture' || 'soil_moisture_adc' => (
          icon: Icons.grass_rounded,
          color: const Color(0xFF8A6A3B)
        ),
      'mq5' || 'mq6' => (icon: Icons.air_rounded, color: const Color(0xFF7E57C2)),
      _ => (icon: Icons.sensors_rounded, color: const Color(0xFF5E7F6B)),
    };

Color coverageColor(GaiaPaletteLike p, CoverageStatus s) => switch (s) {
      CoverageStatus.recorded => p.recorded,
      CoverageStatus.off => p.off,
      CoverageStatus.noReading => p.noReading,
      CoverageStatus.offline => p.offline,
      CoverageStatus.unknown => p.unknown,
    };

/// Tiny adapter so charts can be tested without a full theme.
class GaiaPaletteLike {
  const GaiaPaletteLike({
    required this.recorded,
    required this.off,
    required this.noReading,
    required this.offline,
    required this.unknown,
  });
  final Color recorded;
  final Color off;
  final Color noReading;
  final Color offline;
  final Color unknown;
}
