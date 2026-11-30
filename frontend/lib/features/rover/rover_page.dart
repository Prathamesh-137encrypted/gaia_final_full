import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../core/drive/obstacle_alert.dart';
import '../../core/format.dart';
import '../../core/l10n_ext.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/details_sheet.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../models/farm_data.dart';
import '../../state/rover_controller.dart';
import 'joystick.dart';
import 'obstacle_widgets.dart';
import 'rover_settings_sheet.dart';

/// Rover tab: obstacle banner on top, live preview with distance chip, joystick + STOP,
/// capture, and the three sensor switches.
class RoverPage extends StatefulWidget {
  const RoverPage({super.key, required this.onUseForDiagnosis});

  /// Hands a finished capture to the Diagnose tab.
  final void Function(int requestId, Uint8List? bytes) onUseForDiagnosis;

  @override
  State<RoverPage> createState() => _RoverPageState();
}

class _RoverPageState extends State<RoverPage> with WidgetsBindingObserver {
  late final RoverController _rover = context.read<RoverController>();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _rover.start();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // App paused or hidden: never leave the rover driving.
    if (state != AppLifecycleState.resumed) {
      _rover.stopNow();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    // Tab change / screen dispose: stop polling and send /api/stop.
    _rover.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<RoverController>();
    final status = c.status;

    if (c.loading && status == null) {
      return ListView(
        padding: const EdgeInsets.all(GaiaSpacing.md),
        children: const [
          Skeleton(height: 28, width: 160),
          SizedBox(height: GaiaSpacing.md),
          Skeleton(height: 220, radius: 22),
          SizedBox(height: GaiaSpacing.md),
          Skeleton(height: 90, radius: 22),
        ],
      );
    }
    if (status == null) {
      return StateView(
        icon: c.error == 'network' ? Icons.wifi_off_rounded : Icons.error_outline_rounded,
        title: c.error == 'network' ? l10n.errorNetwork : l10n.errorGeneric,
        onRetry: () => c.start(),
      );
    }
    if (!status.hasDevice) {
      return StateView(icon: Icons.smart_toy_outlined, title: l10n.roverNoDevice);
    }

    return ListView(
      // The joystick claims its touch on contact, so the page never scrolls while it is held.
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(
        GaiaSpacing.md,
        GaiaSpacing.xs,
        GaiaSpacing.md,
        GaiaSpacing.xl,
      ),
      children: [
        ObstacleBanner(alert: c.alert),
        _StatusRow(status: status, onSettings: () => showRoverSettingsSheet(context, c)),
        const SizedBox(height: GaiaSpacing.sm),
        _PreviewCard(controller: c),
        const SizedBox(height: GaiaSpacing.md),
        _DrivePanel(controller: c),
        const SizedBox(height: GaiaSpacing.md),
        _CaptureCard(controller: c, onUse: widget.onUseForDiagnosis),
        const SizedBox(height: GaiaSpacing.md),
        _SwitchCard(
          controller: c,
          toggleKey: 'soil_moisture',
          icon: Icons.grass_rounded,
          title: l10n.switchSoil,
          hint: l10n.switchSoilHint,
        ),
        const SizedBox(height: GaiaSpacing.sm),
        _SwitchCard(
          controller: c,
          toggleKey: 'mq5',
          icon: Icons.air_rounded,
          title: l10n.switchMq5,
          hint: l10n.switchMqHint,
        ),
        const SizedBox(height: GaiaSpacing.sm),
        _SwitchCard(
          controller: c,
          toggleKey: 'mq6',
          icon: Icons.air_rounded,
          title: l10n.switchMq6,
          hint: l10n.switchMqHint,
        ),
        Align(
          alignment: AlignmentDirectional.centerEnd,
          child: DetailsButton(onPressed: () => showRoverDetails(context, c)),
        ),
      ],
    );
  }
}

class _StatusRow extends StatelessWidget {
  const _StatusRow({required this.status, required this.onSettings});

  final RoverStatus status;
  final VoidCallback onSettings;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final locale = Localizations.localeOf(context).languageCode;
    return Row(
      children: [
        Pill(
          label: status.online ? l10n.roverOnline : l10n.roverOffline,
          color: status.online ? p.ok : p.muted,
          icon: status.online ? Icons.wifi_rounded : Icons.wifi_off_rounded,
        ),
        if (status.sessionOpen) ...[
          const SizedBox(width: 8),
          Pill(label: l10n.sessionRunning, color: p.info, icon: Icons.fiber_manual_record),
        ],
        const Spacer(),
        if (status.lastSeen != null)
          Text(
            formatTime(status.lastSeen!, locale),
            style: context.text.labelSmall?.copyWith(color: p.muted),
          ),
        IconButton(
          key: const Key('rover_settings'),
          tooltip: l10n.roverSettings,
          onPressed: onSettings,
          icon: const Icon(Icons.tune_rounded),
        ),
      ],
    );
  }
}

class _PreviewCard extends StatelessWidget {
  const _PreviewCard({required this.controller});
  final RoverController controller;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final c = controller;
    final danger = c.alert.level == AlertLevel.danger;
    return AspectRatio(
      aspectRatio: 4 / 3,
      child: AnimatedContainer(
        duration: GaiaMotion.quick,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(GaiaRadius.card),
          border: Border.all(color: danger ? p.bad : Colors.transparent, width: 3),
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(GaiaRadius.card - 2),
          child: Stack(
            fit: StackFit.expand,
            children: [
              Container(
                color: Colors.black,
                child: c.preview != null
                    ? Image.memory(c.preview!, fit: BoxFit.cover, gaplessPlayback: true)
                    : Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          const Icon(Icons.videocam_off_rounded, color: Colors.white54, size: 40),
                          const SizedBox(height: 8),
                          Text(
                            l10n.roverPreviewWaiting,
                            style: const TextStyle(color: Colors.white70),
                          ),
                        ],
                      ),
              ),
              Positioned(left: 10, top: 10, child: DistanceChip(alert: c.alert)),
            ],
          ),
        ),
      ),
    );
  }
}

/// Joystick + big STOP, or a short explanation when the rover can't be reached directly.
class _DrivePanel extends StatelessWidget {
  const _DrivePanel({required this.controller});
  final RoverController controller;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final c = controller;

    if (!c.canDrive) {
      return GaiaCard(
        child: Row(
          children: [
            Icon(Icons.wifi_tethering_off_rounded, color: p.warn, size: 30),
            const SizedBox(width: 14),
            Expanded(child: Text(l10n.driveNeedsNetwork, style: context.text.bodyMedium)),
          ],
        ),
      );
    }
    return GaiaCard(
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Joystick(
                size: 220,
                onStart: c.driveStart,
                onChanged: c.driveUpdate,
                onEnd: c.driveEnd,
              ),
              _StopButton(onPressed: () => c.stopNow(force: true)),
            ],
          ),
          const SizedBox(height: GaiaSpacing.sm),
          if (c.driveError)
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(Icons.error_outline_rounded, size: 16, color: p.bad),
                const SizedBox(width: 6),
                Text(l10n.driveFailed, style: TextStyle(color: p.bad)),
              ],
            )
          else
            Text(
              l10n.driveHint,
              style: context.text.labelMedium?.copyWith(color: p.muted),
            ),
        ],
      ),
    );
  }
}

class _StopButton extends StatelessWidget {
  const _StopButton({required this.onPressed});
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final red = context.palette.bad;
    return SizedBox(
      width: 96,
      height: 96,
      child: Material(
        color: red,
        shape: const CircleBorder(),
        elevation: 4,
        shadowColor: red.withValues(alpha: 0.5),
        child: InkWell(
          key: const Key('stop_button'),
          customBorder: const CircleBorder(),
          onTap: () {
            HapticFeedback.heavyImpact();
            onPressed();
          },
          child: Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.front_hand_rounded, color: Colors.white, size: 30),
                Text(
                  l10n.driveStop,
                  style: const TextStyle(
                    color: Colors.white,
                    fontWeight: FontWeight.w900,
                    letterSpacing: 1,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _CaptureCard extends StatelessWidget {
  const _CaptureCard({required this.controller, required this.onUse});

  final RoverController controller;
  final void Function(int requestId, Uint8List? bytes) onUse;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = controller;
    return GaiaCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          FilledButton.tonalIcon(
            key: const Key('capture_button'),
            onPressed: c.capturing ? null : c.capture,
            icon: c.capturing
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.photo_camera_rounded),
            label: Text(c.capturing ? l10n.captureWaiting : l10n.capture),
          ),
          if (c.captureExpired)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(l10n.captureExpired, style: TextStyle(color: context.palette.warn)),
            ),
          if (c.captureBytes != null) ...[
            const SizedBox(height: GaiaSpacing.sm),
            ClipRRect(
              borderRadius: BorderRadius.circular(14),
              child: Image.memory(c.captureBytes!, height: 150, fit: BoxFit.cover),
            ),
            const SizedBox(height: GaiaSpacing.sm),
            OutlinedButton.icon(
              onPressed: () => onUse(c.captureId!, c.captureBytes),
              icon: const Icon(Icons.biotech_rounded),
              label: Text(l10n.useForDiagnosis),
            ),
          ],
        ],
      ),
    );
  }
}

class _SwitchCard extends StatelessWidget {
  const _SwitchCard({
    required this.controller,
    required this.toggleKey,
    required this.icon,
    required this.title,
    required this.hint,
  });

  final RoverController controller;
  final String toggleKey;
  final IconData icon;
  final String title;
  final String hint;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final on = controller.switchOn(toggleKey);
    final sw = controller.status?.switches[toggleKey];
    final visual = sensorVisual(toggleKey);
    return GaiaCard(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(9),
            decoration: BoxDecoration(
              color: visual.color.withValues(alpha: 0.14),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(icon, color: visual.color),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: context.text.titleSmall),
                const SizedBox(height: 2),
                if (on && sw != null && sw.warmingUntil != null)
                  _WarmupPill(until: sw.warmingUntil!)
                else
                  Text(
                    hint,
                    style: context.text.labelSmall?.copyWith(color: p.muted),
                  ),
              ],
            ),
          ),
          Switch(
            key: Key('switch_$toggleKey'),
            value: on,
            onChanged: (v) => controller.toggle(toggleKey, v),
          ),
        ],
      ),
    );
  }
}

/// Counts the MQ heater warm-up down once a second; shows the hint again when it ends.
class _WarmupPill extends StatelessWidget {
  const _WarmupPill({required this.until});
  final DateTime until;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return StreamBuilder<int>(
      stream: Stream.periodic(const Duration(seconds: 1), (i) => i),
      builder: (context, _) {
        final left = until.difference(DateTime.now()).inSeconds;
        if (left <= 0) return const SizedBox.shrink();
        return Pill(
          label: l10n.warmingUp(left),
          color: context.palette.warn,
          icon: Icons.local_fire_department_rounded,
        );
      },
    );
  }
}

/// Live status for the Rover tab: everything verbose lives here.
Future<void> showRoverDetails(BuildContext context, RoverController c) {
  final l10n = AppL10n.of(context);
  final live = c.live;
  final s = c.status;
  final direct = live != null && c.controlReachable;
  final distance = direct ? live.distanceCm : s?.distanceCm;
  return showDetailsSheet(
    context,
    title: l10n.detailsLive,
    sections: [
      DetailSection(
        title: l10n.detailsLive,
        initiallyOpen: true,
        child: Column(
          children: [
            DetailRow(l10n.liveSource, direct ? l10n.sourceRover : l10n.sourceBackend),
            DetailRow(
              l10n.liveDistance,
              distance == null ? l10n.obstacleNoEcho : '${distance.round()} cm',
            ),
            DetailRow(
              l10n.liveObstacle,
              (direct ? live.obstacle : (s?.obstacle ?? false)) ? l10n.yes : l10n.no,
            ),
            DetailRow(
              l10n.liveDriving,
              (direct ? live.driving : (s?.driving ?? false)) ? l10n.yes : l10n.no,
            ),
            if (direct) ...[
              DetailRow('L / R', '${live.left} / ${live.right}'),
              if (live.ageMs != null) DetailRow(l10n.liveAge, '${live.ageMs} ms'),
            ],
            if (s?.control != null) DetailRow('Control', s!.control!.via),
          ],
        ),
      ),
      if (s != null)
        DetailSection(
          title: l10n.detailsRaw,
          child: RawJsonView(data: {
            'device_id': s.deviceId,
            'online': s.online,
            'distance_cm': s.distanceCm,
            'obstacle': s.obstacle,
            'driving': s.driving,
            'last_values': s.lastValues,
          }),
        ),
    ],
  );
}
