import 'package:flutter/material.dart';

import '../../core/drive/obstacle_alert.dart';
import '../../core/theme/app_theme.dart';
import '../../l10n/app_localizations.dart';

/// Non-blocking banner at the top of the Rover screen. It is part of the page layout, never a
/// modal, so it can't cover the joystick. Silence is never shown as "safe": stale data has its own tier.
class ObstacleBanner extends StatelessWidget {
  const ObstacleBanner({super.key, required this.alert});

  final ObstacleAlert alert;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final cm = alert.distanceCm?.round() ?? 0;

    final (Color color, IconData icon, String text)? spec = switch (alert.level) {
      AlertLevel.none => null,
      AlertLevel.caution => (p.warn, Icons.warning_amber_rounded, l10n.obstacleAhead(cm)),
      AlertLevel.danger => (p.bad, Icons.report_rounded, l10n.obstacleDanger(cm)),
      AlertLevel.unavailable => (p.muted, Icons.sensors_off_rounded, l10n.obstacleUnavailable),
    };

    return AnimatedSize(
      duration: GaiaMotion.quick,
      alignment: Alignment.topCenter,
      child: spec == null
          ? const SizedBox(width: double.infinity)
          : Container(
              key: ValueKey(alert.level),
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: GaiaSpacing.sm),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              decoration: BoxDecoration(
                color: alert.level == AlertLevel.danger ? spec.$1 : spec.$1.withValues(alpha: 0.16),
                borderRadius: BorderRadius.circular(GaiaRadius.control),
                border: Border.all(color: spec.$1.withValues(alpha: 0.6)),
              ),
              child: Row(
                children: [
                  Icon(
                    spec.$2,
                    color: alert.level == AlertLevel.danger ? Colors.white : spec.$1,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      spec.$3,
                      style: context.text.titleSmall?.copyWith(
                        color: alert.level == AlertLevel.danger ? Colors.white : spec.$1,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ],
              ),
            ),
    );
  }
}

/// Small distance readout drawn over the live preview.
class DistanceChip extends StatelessWidget {
  const DistanceChip({super.key, required this.alert});

  final ObstacleAlert alert;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final Color bg = switch (alert.level) {
      AlertLevel.caution => p.warn,
      AlertLevel.danger => p.bad,
      _ => Colors.black.withValues(alpha: 0.55),
    };
    final text = alert.isUnavailable || alert.distanceCm == null
        ? '— cm'
        : '${alert.distanceCm!.round()} cm';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(GaiaRadius.pill)),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            alert.isUnavailable ? Icons.sensors_off_rounded : Icons.straighten_rounded,
            size: 15,
            color: Colors.white,
          ),
          const SizedBox(width: 5),
          Text(
            text,
            style: const TextStyle(
              color: Colors.white,
              fontWeight: FontWeight.w800,
              fontSize: 13,
            ),
          ),
        ],
      ),
    );
  }
}
