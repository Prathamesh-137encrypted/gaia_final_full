import 'package:flutter/material.dart';

import '../../core/theme/app_theme.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../state/rover_controller.dart';

/// Obstacle stop distance (5..100 cm), sent to the rover's `/api/config`.
Future<void> showRoverSettingsSheet(BuildContext context, RoverController rover) {
  return showModalBottomSheet<void>(
    context: context,
    builder: (_) => _RoverSettingsSheet(rover: rover),
  );
}

class _RoverSettingsSheet extends StatefulWidget {
  const _RoverSettingsSheet({required this.rover});
  final RoverController rover;

  @override
  State<_RoverSettingsSheet> createState() => _RoverSettingsSheetState();
}

class _RoverSettingsSheetState extends State<_RoverSettingsSheet> {
  late double _cm = widget.rover.obstacleStopCm.toDouble().clamp(5, 100);
  bool _busy = false;

  Future<void> _apply() async {
    final l10n = AppL10n.of(context);
    final navigator = Navigator.of(context);
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = true);
    final ok = await widget.rover.setObstacleStop(_cm.round());
    if (!mounted) return;
    setState(() => _busy = false);
    if (ok) {
      navigator.pop();
      messenger.showSnackBar(SnackBar(content: Text(l10n.saved)));
    } else {
      showError(context, l10n.driveFailed);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final canSend = widget.rover.canDrive;
    return Padding(
      padding: const EdgeInsets.fromLTRB(GaiaSpacing.lg, 0, GaiaSpacing.lg, GaiaSpacing.xl),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(l10n.roverSettings, style: context.text.titleLarge),
          const SizedBox(height: GaiaSpacing.md),
          Row(
            children: [
              Expanded(child: Text(l10n.obstacleStopDistance, style: context.text.titleSmall)),
              Text('${_cm.round()} cm', style: context.text.titleMedium),
            ],
          ),
          Slider(
            key: const Key('obstacle_slider'),
            value: _cm,
            min: 5,
            max: 100,
            divisions: 19,
            label: '${_cm.round()} cm',
            onChanged: (v) => setState(() => _cm = v),
          ),
          Text(
            l10n.obstacleStopHint,
            style: context.text.bodySmall?.copyWith(color: context.palette.muted),
          ),
          const SizedBox(height: GaiaSpacing.md),
          if (!canSend)
            Padding(
              padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
              child: Text(
                l10n.driveNeedsNetwork,
                style: TextStyle(color: context.palette.warn),
              ),
            ),
          FilledButton(
            onPressed: canSend && !_busy ? _apply : null,
            child: _busy
                ? const SizedBox(
                    width: 22,
                    height: 22,
                    child: CircularProgressIndicator(strokeWidth: 2.4),
                  )
                : Text(l10n.save),
          ),
        ],
      ),
    );
  }
}
