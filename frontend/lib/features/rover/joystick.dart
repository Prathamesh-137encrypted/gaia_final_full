import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/drive/joystick_mixer.dart';
import '../../core/theme/app_theme.dart';

/// Claims a single touch the moment it lands, so no scroll view or parent drag recognizer can
/// ever take it over (a normal pan recognizer only wins after ~18-36 px of movement, by which
/// time the page behind the stick would already be scrolling).
class _StickRecognizer extends OneSequenceGestureRecognizer {
  _StickRecognizer({
    required this.onDown,
    required this.onMove,
    required this.onEnd,
  });

  final ValueChanged<Offset> onDown;
  final ValueChanged<Offset> onMove;
  final VoidCallback onEnd;
  int? _pointer;

  @override
  void addAllowedPointer(PointerDownEvent event) {
    if (_pointer != null) return; // one finger drives; others are ignored
    _pointer = event.pointer;
    startTrackingPointer(event.pointer, event.transform);
    resolve(GestureDisposition.accepted);
    onDown(event.localPosition);
  }

  @override
  void handleEvent(PointerEvent event) {
    if (event.pointer != _pointer) return;
    if (event is PointerMoveEvent) {
      onMove(event.localPosition);
    } else if (event is PointerUpEvent || event is PointerCancelEvent) {
      final p = _pointer!;
      _pointer = null;
      stopTrackingPointer(p);
      onEnd();
    }
  }

  @override
  void didStopTrackingLastPointer(int pointer) {}

  @override
  String get debugDescription => 'joystick stick';
}

/// Large custom-painted virtual joystick.
///
/// The stick claims its touch immediately (see [_StickRecognizer]), so the surrounding page
/// can never scroll while it is held. Reports start / changed / end; the caller decides how
/// often to send.
class Joystick extends StatefulWidget {
  const Joystick({
    super.key,
    required this.onStart,
    required this.onChanged,
    required this.onEnd,
    this.size = 236,
    this.enabled = true,
  });

  final VoidCallback onStart;
  final ValueChanged<DriveCommand> onChanged;
  final VoidCallback onEnd;
  final double size;
  final bool enabled;

  @override
  State<Joystick> createState() => _JoystickState();
}

class _JoystickState extends State<Joystick> {
  bool _active = false;
  Offset _knob = Offset.zero; // normalised, x right, y up

  double get _radius => widget.size / 2;

  void _down(Offset local) {
    if (!widget.enabled || _active) return;
    _active = true;
    HapticFeedback.selectionClick();
    widget.onStart();
    _move(local);
  }

  void _move(Offset local) {
    if (!_active || !mounted) return;
    final dx = (local.dx - _radius) / _radius;
    final dy = -(local.dy - _radius) / _radius;
    final len = math.sqrt(dx * dx + dy * dy);
    final k = len > 1 ? Offset(dx / len, dy / len) : Offset(dx, dy);
    setState(() => _knob = k);
    widget.onChanged(mixJoystick(k.dx, k.dy));
  }

  void _release() {
    if (!_active) return;
    _active = false;
    if (mounted) setState(() => _knob = Offset.zero);
    widget.onEnd();
  }

  @override
  void dispose() {
    // Never leave a held stick behind. Clearing the flag first makes a late release a no-op
    // instead of a second stop.
    if (_active) {
      _active = false;
      widget.onEnd();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = context.scheme;
    final p = context.palette;
    return Semantics(
      label: 'Joystick',
      child: RawGestureDetector(
        behavior: HitTestBehavior.opaque,
        gestures: {
          _StickRecognizer: GestureRecognizerFactoryWithHandlers<_StickRecognizer>(
            () => _StickRecognizer(onDown: _down, onMove: _move, onEnd: _release),
            (r) {},
          ),
        },
        child: SizedBox(
          width: widget.size,
          height: widget.size,
          child: CustomPaint(
            painter: _JoystickPainter(
              knob: _knob,
              active: _active,
              enabled: widget.enabled,
              ring: p.line,
              base: scheme.surfaceContainerHighest,
              accent: scheme.primary,
              muted: p.muted,
            ),
          ),
        ),
      ),
    );
  }
}

class _JoystickPainter extends CustomPainter {
  _JoystickPainter({
    required this.knob,
    required this.active,
    required this.enabled,
    required this.ring,
    required this.base,
    required this.accent,
    required this.muted,
  });

  final Offset knob;
  final bool active;
  final bool enabled;
  final Color ring;
  final Color base;
  final Color accent;
  final Color muted;

  @override
  void paint(Canvas canvas, Size size) {
    final c = size.center(Offset.zero);
    final r = size.width / 2;
    canvas.drawCircle(
      c,
      r,
      Paint()
        ..shader = RadialGradient(
          colors: [base, base.withValues(alpha: 0.6)],
        ).createShader(Rect.fromCircle(center: c, radius: r)),
    );
    canvas.drawCircle(
      c,
      r - 1,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2
        ..color = ring,
    );
    canvas.drawCircle(
      c,
      r * 0.55,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2
        ..color = ring,
    );

    // Direction chevrons.
    final arrow = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3
      ..strokeCap = StrokeCap.round
      ..color = muted.withValues(alpha: 0.7);
    void chevron(double angle) {
      final tip = c + Offset(math.cos(angle), -math.sin(angle)) * (r - 22);
      final a1 = angle + math.pi * 0.8;
      final a2 = angle - math.pi * 0.8;
      canvas.drawLine(tip, tip + Offset(math.cos(a1), -math.sin(a1)) * 9, arrow);
      canvas.drawLine(tip, tip + Offset(math.cos(a2), -math.sin(a2)) * 9, arrow);
    }

    for (final a in [math.pi / 2, math.pi, 3 * math.pi / 2, 0.0]) {
      chevron(a);
    }

    final knobR = r * 0.30;
    final maxTravel = r - knobR - 6;
    final pos = c + Offset(knob.dx, -knob.dy) * maxTravel;
    final color = enabled ? accent : muted;
    canvas.drawCircle(
      pos + const Offset(0, 4),
      knobR,
      Paint()
        ..color = Colors.black.withValues(alpha: 0.18)
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 8),
    );
    canvas.drawCircle(
      pos,
      knobR,
      Paint()
        ..shader = RadialGradient(
          center: const Alignment(-0.3, -0.4),
          colors: [
            Color.lerp(color, Colors.white, active ? 0.18 : 0.30)!,
            color,
          ],
        ).createShader(Rect.fromCircle(center: pos, radius: knobR)),
    );
  }

  @override
  bool shouldRepaint(_JoystickPainter old) =>
      old.knob != knob || old.active != active || old.enabled != enabled || old.accent != accent;
}
