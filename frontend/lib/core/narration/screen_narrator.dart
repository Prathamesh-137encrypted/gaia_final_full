import '../../l10n/app_localizations.dart';
import '../../models/diagnosis.dart';
import '../../state/chat_controller.dart';
import '../../state/diagnose_controller.dart';
import '../../state/home_controller.dart';
import '../../state/rover_controller.dart';
import '../drive/obstacle_alert.dart';
import '../format.dart';
import '../l10n_ext.dart';

/// Maximum characters sent per voice request so narration stays concise.
const int maxNarrationChars = 1400;

/// Removes markdown syntax and URLs so TTS voices read screen content naturally.
String cleanSpeechText(String raw) {
  var text = raw
      .replaceAllMapped(RegExp(r'\[([^\]]+)\]\([^)]+\)'), (m) => m[1]!)
      .replaceAll(RegExp(r'https?://\S+'), '')
      .replaceAll(RegExp(r'[*_`#>]'), ' ')
      .replaceAll(RegExp(r'\s*\n+\s*'), '. ')
      .replaceAll(RegExp(r'\s{2,}'), ' ')
      .replaceAll(RegExp(r'\.\s*\.+'), '.')
      .trim();
  return text;
}

/// Clips [parts] into a clean speech string up to [maxNarrationChars].
String _joinSpeechParts(List<String> parts) {
  final cleaned = <String>[];
  for (final raw in parts) {
    final piece = cleanSpeechText(raw);
    if (piece.isEmpty) continue;
    final ended = RegExp(r'[.!?।\u0964]$').hasMatch(piece) ? piece : '$piece.';
    cleaned.add(ended);
  }
  if (cleaned.isEmpty) return '';
  final joined = cleaned.join(' ');
  if (joined.length <= maxNarrationChars) return joined;
  final cut = joined.substring(0, maxNarrationChars).trimRight();
  final lastSpace = cut.lastIndexOf(' ');
  return lastSpace > 100 ? '${cut.substring(0, lastSpace)}…' : '$cut…';
}

/// Builds localized speech text representing whatever data is shown on [tabIndex].
///
/// Tabs follow [GaiaShell] order: 0 = Home, 1 = Ask, 2 = Diagnose, 3 = Rover.
String buildScreenNarration({
  required int tabIndex,
  required AppL10n l10n,
  required HomeController home,
  required ChatController chat,
  required DiagnoseController diagnose,
  required RoverController rover,
}) {
  return switch (tabIndex) {
    0 => _homeNarration(l10n, home),
    1 => _askNarration(l10n, chat),
    2 => _diagnoseNarration(l10n, diagnose),
    3 => _roverNarration(l10n, rover),
    _ => '',
  };
}

String _homeNarration(AppL10n l10n, HomeController home) {
  final data = home.data;
  if (data == null) {
    if (home.error == 'network') return l10n.errorNetwork;
    if (home.error != null) return l10n.errorGeneric;
    return '';
  }
  final parts = <String>[
    data.rover.online ? l10n.roverOnline : l10n.roverOffline,
  ];
  final note = l10n.noteText(data.note);
  if (note != null && note.isNotEmpty) {
    parts.add('${l10n.today}: $note');
  }
  if (data.tiles.isEmpty) {
    parts.add('${l10n.noSensorData}. ${l10n.noSensorDataHint}');
  } else {
    for (final tile in data.tiles) {
      final v = tile.value;
      if (v == null) continue;
      final name = l10n.sensorName(tile.sensor);
      final val = formatValue(v, tile.unit, decimals: sensorDecimals(tile.sensor));
      final band = tile.band == null ? '' : l10n.bandName(tile.band!.key);
      if (band.isNotEmpty && band != l10n.bandUnknown) {
        parts.add('$name: $val ($band)');
      } else {
        parts.add('$name: $val');
      }
    }
  }
  return _joinSpeechParts(parts);
}

String _askNarration(AppL10n l10n, ChatController chat) {
  for (final msg in chat.messages.reversed) {
    if (msg.isUser || msg.pending) continue;
    if (msg.error != null) {
      if (msg.error == 'network') return l10n.errorNetwork;
      if (msg.error == 'unavailable') return l10n.askUnavailable;
      return l10n.errorGeneric;
    }
    final resp = msg.response;
    final parts = <String>[];
    if (resp != null) {
      final d = resp.display;
      if (d.headline.trim().isNotEmpty) {
        parts.add(d.headline);
      }
      parts.addAll(d.notes);
      for (final chart in d.charts) {
        if (chart.value != null && chart.title.trim().isNotEmpty) {
          final val = formatValue(
            chart.value!,
            chart.unit,
            decimals: sensorDecimals(chart.sensor ?? ''),
          );
          final band = chart.bandLabel?.trim();
          parts.add(
            band != null && band.isNotEmpty
                ? '${chart.title}: $val ($band)'
                : '${chart.title}: $val',
          );
        }
      }
      if (d.advice != null && d.advice!.trim().isNotEmpty) {
        parts.add(d.advice!);
      }
      if (d.notes.isEmpty &&
          (d.advice == null || d.advice!.trim().isEmpty) &&
          resp.answerText.trim().isNotEmpty &&
          resp.answerText.trim() != d.headline.trim()) {
        parts.add(resp.answerText);
      }
      if (parts.isEmpty) {
        if (resp.isUnavailable) {
          parts.add(l10n.askUnavailable);
        } else if (resp.isPartial) {
          parts.add(l10n.askPartial);
        } else if (resp.answerText.trim().isNotEmpty) {
          parts.add(resp.answerText);
        }
      }
    }
    if (parts.isEmpty && msg.text.trim().isNotEmpty) {
      parts.add(msg.text);
    }
    final joined = _joinSpeechParts(parts);
    if (joined.isNotEmpty) return joined;
  }
  return '';
}

String _diagnoseNarration(AppL10n l10n, DiagnoseController diagnose) {
  final current = diagnose.current;
  if (current == null) {
    if (diagnose.error == 'network') return l10n.errorNetwork;
    if (diagnose.error != null) return l10n.diagFailed;
    return '';
  }
  if (current.status == DiagnosisStatus.processing) {
    return l10n.diagAnalyzing;
  }
  if (current.status == DiagnosisStatus.failed) {
    return l10n.diagFailed;
  }
  final res = current.result;
  if (res == null) return current.error ?? '';
  final visual = res.visual;
  if (!visual.isPlant && res.display.isEmpty) {
    return l10n.diagNotPlant;
  }

  final parts = <String>[];
  final existingLower = <String>{};
  void addUnique(String raw) {
    final trimmed = raw.trim();
    if (trimmed.isEmpty) return;
    final key = trimmed.toLowerCase();
    if (existingLower.add(key)) parts.add(trimmed);
  }

  if (res.display.headline.trim().isNotEmpty) addUnique(res.display.headline);
  for (final n in res.display.notes) {
    addUnique(n);
  }
  if (!visual.isPlant && parts.isEmpty) {
    return l10n.diagNotPlant;
  }
  if (visual.isPlant) {
    final plant = visual.plant?.trim() ?? '';
    if (plant.isNotEmpty) addUnique(plant);
    final health = l10n.healthLabel(visual.healthStatus);
    if (health.isNotEmpty && visual.healthStatus.trim().isNotEmpty) {
      addUnique(health);
    }
    final diagnosis = visual.diagnosis?.trim() ?? '';
    if (diagnosis.isNotEmpty) addUnique(diagnosis);
    for (final ev in visual.evidence) {
      addUnique(ev);
    }
    final sev = visual.severity.trim();
    if (sev.isNotEmpty && sev != 'unknown') {
      addUnique(l10n.severityName(sev));
    }
  }
  if (res.display.advice != null && res.display.advice!.trim().isNotEmpty) {
    addUnique(res.display.advice!);
  }
  return _joinSpeechParts(parts);
}

String _roverNarration(AppL10n l10n, RoverController rover) {
  final status = rover.status;
  if (status == null) {
    if (rover.error == 'network') return l10n.errorNetwork;
    if (rover.error != null) return l10n.errorGeneric;
    return '';
  }
  if (!status.hasDevice) return l10n.roverNoDevice;

  final parts = <String>[
    status.online ? l10n.roverOnline : l10n.roverOffline,
  ];
  if (status.sessionOpen) {
    parts.add(l10n.sessionRunning);
  }

  final alert = rover.alert;
  final dist = alert.distanceCm ?? status.distanceCm;
  switch (alert.level) {
    case AlertLevel.danger:
      if (dist != null) parts.add(l10n.obstacleDanger(dist.round()));
    case AlertLevel.caution:
      if (dist != null) parts.add(l10n.obstacleAhead(dist.round()));
    case AlertLevel.none:
      if (alert.noEcho) {
        parts.add(l10n.obstacleNoEcho);
      } else if (dist != null) {
        parts.add('${l10n.liveDistance}: ${dist.round()} cm');
      }
    case AlertLevel.unavailable:
      if (dist != null) {
        parts.add('${l10n.liveDistance}: ${dist.round()} cm');
      } else {
        parts.add(l10n.obstacleUnavailable);
      }
  }

  for (final key in status.switches.keys) {
    final label = switch (key) {
      'soil' || 'soil_probe' || 'soil_moisture' => l10n.switchSoil,
      'mq5' => l10n.switchMq5,
      'mq6' => l10n.switchMq6,
      _ => key,
    };
    parts.add('$label: ${rover.switchOn(key) ? l10n.yes : l10n.no}');
  }
  return _joinSpeechParts(parts);
}
