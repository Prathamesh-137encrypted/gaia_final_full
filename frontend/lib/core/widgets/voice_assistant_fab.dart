import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// Floating voice assistant trigger with ambient levitation, pointer hover
/// lift/glow, and expanding acoustic waves while narrating.
class VoiceAssistantFab extends StatefulWidget {
  const VoiceAssistantFab({
    super.key = const Key('voice_assistant_fab'),
    required this.busy,
    required this.speaking,
    required this.tooltip,
    required this.onPressed,
    this.ambientFloat = true,
  });

  final bool busy;
  final bool speaking;
  final String tooltip;
  final VoidCallback onPressed;

  /// Enables gentle idle vertical levitation when system animations are active.
  final bool ambientFloat;

  @override
  State<VoiceAssistantFab> createState() => _VoiceAssistantFabState();
}

class _VoiceAssistantFabState extends State<VoiceAssistantFab>
    with TickerProviderStateMixin {
  late final AnimationController _floatCtrl;
  late final AnimationController _pulseCtrl;
  bool _hovered = false;
  bool _pressed = false;
  bool _focused = false;

  @override
  void initState() {
    super.initState();
    _floatCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 2400),
    );
    _pulseCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1300),
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncAnimations();
  }

  @override
  void didUpdateWidget(covariant VoiceAssistantFab oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.speaking != widget.speaking ||
        oldWidget.busy != widget.busy ||
        oldWidget.ambientFloat != widget.ambientFloat) {
      _syncAnimations();
    }
  }

  void _syncAnimations() {
    final reducedMotion =
        MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (widget.ambientFloat && !reducedMotion) {
      if (!_floatCtrl.isAnimating) {
        _floatCtrl.repeat(reverse: true);
      }
    } else {
      _floatCtrl.stop();
      _floatCtrl.value = 0;
    }

    if ((widget.speaking || widget.busy) && !reducedMotion) {
      if (!_pulseCtrl.isAnimating) {
        _pulseCtrl.repeat();
      }
    } else {
      _pulseCtrl.stop();
      _pulseCtrl.value = 0;
    }
  }

  @override
  void dispose() {
    _floatCtrl.dispose();
    _pulseCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = context.scheme;
    final activeHighlight = _hovered || _focused;
    final scale = _pressed ? 0.94 : (activeHighlight ? 1.09 : 1.0);
    final baseColor = widget.speaking ? scheme.error : scheme.primary;
    final iconColor = widget.speaking ? scheme.onError : scheme.onPrimary;

    return Semantics(
      button: true,
      label: widget.tooltip,
      child: Tooltip(
        message: widget.tooltip,
        child: FocusableActionDetector(
          onShowHoverHighlight: (v) {
            if (_hovered != v) setState(() => _hovered = v);
          },
          onShowFocusHighlight: (v) {
            if (_focused != v) setState(() => _focused = v);
          },
          child: MouseRegion(
            cursor: SystemMouseCursors.click,
            onEnter: (_) => setState(() => _hovered = true),
            onExit: (_) => setState(() {
              _hovered = false;
              _pressed = false;
            }),
            child: AnimatedBuilder(
              animation: Listenable.merge([_floatCtrl, _pulseCtrl]),
              builder: (context, child) {
                final floatDy = widget.ambientFloat
                    ? -3.5 * math.sin(_floatCtrl.value * math.pi)
                    : 0.0;
                final hoverDy = activeHighlight ? -3.0 : 0.0;
                return Transform.translate(
                  offset: Offset(0, floatDy + hoverDy),
                  child: SizedBox(
                    width: 68,
                    height: 68,
                    child: Stack(
                      alignment: Alignment.center,
                      children: [
                        if (widget.speaking || widget.busy)
                          _RippleAura(
                            progress: _pulseCtrl.value,
                            color: baseColor,
                          ),
                        if (activeHighlight)
                          AnimatedContainer(
                            duration: GaiaMotion.quick,
                            width: 64,
                            height: 64,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: baseColor.withValues(alpha: 0.38),
                                width: 2.5,
                              ),
                            ),
                          ),
                        child!,
                      ],
                    ),
                  ),
                );
              },
              child: AnimatedScale(
                scale: scale,
                duration: GaiaMotion.quick,
                curve: Curves.easeOutBack,
                child: AnimatedContainer(
                  duration: GaiaMotion.quick,
                  curve: Curves.easeOutCubic,
                  width: 56,
                  height: 56,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [
                        Color.lerp(baseColor, Colors.white, activeHighlight ? 0.16 : 0.08)!,
                        baseColor,
                      ],
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: baseColor.withValues(alpha: activeHighlight ? 0.42 : 0.28),
                        blurRadius: activeHighlight ? 20 : 12,
                        spreadRadius: activeHighlight ? 2 : 0,
                        offset: Offset(0, activeHighlight ? 7 : 4),
                      ),
                    ],
                  ),
                  child: Material(
                    color: Colors.transparent,
                    shape: const CircleBorder(),
                    child: InkWell(
                      customBorder: const CircleBorder(),
                      onTap: widget.onPressed,
                      onTapDown: (_) => setState(() => _pressed = true),
                      onTapUp: (_) => setState(() => _pressed = false),
                      onTapCancel: () => setState(() => _pressed = false),
                      child: Center(
                        child: AnimatedSwitcher(
                          duration: GaiaMotion.quick,
                          transitionBuilder: (child, anim) => ScaleTransition(
                            scale: anim,
                            child: FadeTransition(opacity: anim, child: child),
                          ),
                          child: widget.busy
                              ? SizedBox(
                                  key: const ValueKey('voice_busy'),
                                  width: 22,
                                  height: 22,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2.4,
                                    valueColor: AlwaysStoppedAnimation(iconColor),
                                  ),
                                )
                              : widget.speaking
                                  ? Icon(
                                      Icons.stop_rounded,
                                      key: const ValueKey('voice_stop'),
                                      color: iconColor,
                                      size: 28,
                                    )
                                  : Icon(
                                      Icons.record_voice_over_rounded,
                                      key: const ValueKey('voice_idle'),
                                      color: iconColor,
                                      size: 26,
                                    ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _RippleAura extends StatelessWidget {
  const _RippleAura({required this.progress, required this.color});

  final double progress;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final size = 56 + (16 * progress);
    final alpha = (1.0 - progress).clamp(0.0, 1.0) * 0.35;
    return IgnorePointer(
      child: Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          border: Border.all(
            color: color.withValues(alpha: alpha),
            width: 2.5,
          ),
        ),
      ),
    );
  }
}
