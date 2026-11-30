import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/scheduler.dart';

import '../core/drive/joystick_mixer.dart';
import '../core/drive/obstacle_alert.dart';
import '../models/farm_data.dart';
import '../services/api_exceptions.dart';
import '../services/control_client.dart';
import '../services/gaia_api.dart';

/// Rover tab: backend status + preview, authenticated proxy driving, obstacle alerts, switches and capture.
///
/// Driving and obstacle live-state go through the authenticated Backend proxy (`/api/v1/rover/*`)
/// so `X-Control-Key` never leaves the server. Whenever the tab is left, the app is paused or the
/// controller is disposed, a stop command is sent.
class RoverController extends ChangeNotifier {
  RoverController({
    required this.api,
    this.onDanger,
    DateTime Function()? clock,
    this.statusInterval = const Duration(seconds: 3),
    this.previewInterval = const Duration(milliseconds: 1200),
    this.liveInterval = const Duration(milliseconds: 400),
    this.driveInterval = const Duration(milliseconds: 120),
    this.captureInterval = const Duration(seconds: 1),
    this.stopAttempts = 3,
    this.stopRetryDelay = const Duration(milliseconds: 150),
  }) : _now = clock ?? DateTime.now;

  final GaiaApi api;
  final DateTime Function() _now;

  /// Haptic/sound hook fired when the alert rises into the red tier.
  final VoidCallback? onDanger;

  final Duration statusInterval;
  final Duration previewInterval;
  final Duration liveInterval;
  final Duration driveInterval;
  final Duration captureInterval;
  final int stopAttempts;
  final Duration stopRetryDelay;

  // --- observable state ---
  RoverStatus? status;
  bool loading = true;

  /// 'network' | 'generic'
  String? error;
  Uint8List? preview;
  ObstacleAlert alert = ObstacleAlert.unavailable;
  RoverLiveState? live;
  bool controlReachable = true;
  bool driveError = false;
  int obstacleStopCm = 20;

  int? captureId;
  bool capturing = false;
  bool captureExpired = false;
  Uint8List? captureBytes;

  // --- internals ---
  DateTime? _liveAt;
  DateTime? _statusAt;
  int _liveFailures = 0;
  final _tracker = ObstacleAlertTracker();
  final Map<String, bool> _pendingSwitches = {};

  Timer? _statusTimer;
  Timer? _previewTimer;
  Timer? _liveTimer;
  Timer? _driveTimer;
  bool _statusBusy = false;
  bool _previewBusy = false;
  bool _liveBusy = false;
  bool _disposed = false;

  final _limiter = RateLimiter(const Duration(milliseconds: 100));
  DriveCommand _command = DriveCommand.stop;
  bool _held = false;

  bool get hasDevice => status?.hasDevice ?? false;

  /// Driving works while Backend reports proxied rover control available and reachable.
  bool get canDrive => (status?.control?.available ?? false) && controlReachable;
  bool get isHeld => _held;

  /// True when the status loaded but gives no way to reach the rover.
  bool get needsRoverNetwork => status != null && status!.hasDevice && !canDrive;

  bool switchOn(String key) =>
      _pendingSwitches[key] ?? status?.switches[key]?.desired ?? false;

  // ------------------------------------------------------------------ lifecycle

  void start() {
    _pollStatus();
    _pollPreview();
    _statusTimer?.cancel();
    _previewTimer?.cancel();
    _liveTimer?.cancel();
    if (statusInterval != Duration.zero) {
      _statusTimer = Timer.periodic(statusInterval, (_) => _pollStatus());
    }
    if (previewInterval != Duration.zero) {
      _previewTimer = Timer.periodic(previewInterval, (_) => _pollPreview());
    }
    if (liveInterval != Duration.zero) {
      _liveTimer = Timer.periodic(liveInterval, (_) => _pollLive());
    }
  }

  /// One immediate refresh of everything the timers poll (also used by tests).
  Future<void> pollOnce() async {
    await _pollStatus();
    await _pollLive();
  }

  /// Tab hidden / app paused: stop polling and make sure the rover is not left driving.
  Future<void> stop() async {
    _statusTimer?.cancel();
    _previewTimer?.cancel();
    _liveTimer?.cancel();
    _statusTimer = _previewTimer = _liveTimer = null;
    await stopNow();
  }

  @override
  void dispose() {
    _disposed = true;
    _statusTimer?.cancel();
    _previewTimer?.cancel();
    _liveTimer?.cancel();
    _driveTimer?.cancel();
    if (status?.control?.available ?? false) {
      // Best effort: never leave the rover moving because a screen went away.
      unawaited(api.roverStop().catchError((Object _) {}));
    }
    super.dispose();
  }

  /// Notifies listeners, deferring to after the frame when called mid-frame: leaving the tab
  /// makes widgets (joystick, page) call into this controller while the tree is being torn down.
  void _notify() {
    if (_disposed) return;
    if (SchedulerBinding.instance.schedulerPhase == SchedulerPhase.persistentCallbacks) {
      SchedulerBinding.instance.addPostFrameCallback((_) {
        if (!_disposed) notifyListeners();
      });
      return;
    }
    notifyListeners();
  }

  // -------------------------------------------------------------------- polling

  Future<void> _pollStatus() async {
    if (_statusBusy) return;
    _statusBusy = true;
    try {
      final s = await api.roverStatus();
      status = s;
      _statusAt = _now();
      error = null;
      _syncControl(s.control);
      if (!_directFresh) _refreshAlert(fresh: true);
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
      _refreshAlert(fresh: false);
    } finally {
      _statusBusy = false;
      loading = false;
      _notify();
    }
  }

  Future<void> _pollPreview() async {
    if (_previewBusy) return;
    _previewBusy = true;
    try {
      final bytes = await api.roverPreview();
      if (bytes != null && bytes.isNotEmpty) preview = bytes;
      _notify();
    } on ApiException {
      // Keep the last frame.
    } finally {
      _previewBusy = false;
    }
  }

  Future<void> _pollLive() async {
    if (!(status?.control?.available ?? false)) {
      _refreshAlert(fresh: false);
      return;
    }
    if (_liveBusy) return;
    _liveBusy = true;
    try {
      final st = await api.roverState();
      live = st;
      _liveAt = _now();
      _liveFailures = 0;
      controlReachable = true;
      _refreshAlert(fresh: true);
    } on ApiException {
      _liveFailures++;
      if (_liveFailures >= 3) controlReachable = false;
      _refreshAlert(fresh: false);
    } finally {
      _liveBusy = false;
      _notify();
    }
  }

  void _syncControl(ControlInfo? info) {
    if (info == null || !info.available) {
      _liveFailures = 0;
      controlReachable = false;
      live = null;
      _liveAt = null;
      return;
    }
    if (!controlReachable && _liveFailures == 0) {
      controlReachable = true;
    }
  }

  bool get _directFresh {
    final at = _liveAt;
    return controlReachable &&
        live != null &&
        at != null &&
        _now().difference(at) <= staleAfter;
  }

  /// Picks the freshest source (rover first, backend as fallback) and applies the alert rules.
  void _refreshAlert({required bool fresh}) {
    final now = _now();
    double? distance;
    DateTime? at;
    int? age;
    if (_directFresh) {
      distance = live!.distanceCm;
      at = _liveAt;
      age = live!.ageMs;
    } else if (status != null && status!.online && _statusAt != null) {
      distance = status!.distanceCm;
      at = _statusAt;
    }
    if (!fresh) {
      // Only staleness can change without a new reading; silence must never read as "safe".
      if (isAlertDataStale(receivedAt: at, now: now, ageMs: age)) {
        _setAlert(ObstacleAlert.unavailable);
      }
      return;
    }
    _setAlert(resolveAlert(
      tracker: _tracker,
      distanceCm: distance,
      receivedAt: at,
      now: now,
      ageMs: age,
    ));
  }

  void _setAlert(ObstacleAlert next) {
    final rising = next.level == AlertLevel.danger && alert.level != AlertLevel.danger;
    alert = next;
    if (next.isUnavailable) _tracker.reset();
    if (rising) onDanger?.call();
  }

  // -------------------------------------------------------------------- driving

  void driveStart() {
    if (!canDrive) return;
    _held = true;
    _command = DriveCommand.stop;
    _limiter.reset();
    _driveTimer?.cancel();
    _driveTimer = Timer.periodic(driveInterval, (_) => _sendDrive());
    _sendDrive(force: true);
    _notify();
  }

  void driveUpdate(DriveCommand command) {
    if (!_held) return;
    _command = command;
    _sendDrive();
  }

  Future<void> driveEnd() async {
    if (!_held) return;
    await stopNow();
  }

  /// STOP button, joystick release, tab change, app pause and dispose all end up here.
  ///
  /// [force] is used by the STOP button: an explicit stop is always sent, even if the app
  /// believes nothing is moving.
  Future<void> stopNow({bool force = false}) async {
    final wasHeld = _held;
    _held = false;
    _driveTimer?.cancel();
    _driveTimer = null;
    _command = DriveCommand.stop;
    if (force || wasHeld || (status?.driving ?? false) || (live?.driving ?? false)) {
      await _sendStop();
    }
    if (wasHeld) _notify();
  }

  void _sendDrive({bool force = false}) {
    if (!_held || !(status?.control?.available ?? false)) return;
    final allowed = _limiter.tryAcquire(_now());
    if (!allowed && !force) return;
    api.roverDrive(_command).catchError((Object _) {
      if (!driveError) {
        driveError = true;
        _notify();
      }
    });
  }

  Future<void> _sendStop() async {
    if (!(status?.control?.available ?? false)) return;
    for (var i = 0; i < stopAttempts; i++) {
      try {
        await api.roverStop();
        driveError = false;
        return;
      } on ApiException {
        if (i < stopAttempts - 1) await Future<void>.delayed(stopRetryDelay);
      }
    }
    driveError = true;
    _notify();
  }

  /// Returns false when the rover can't be reached.
  Future<bool> setObstacleStop(int cm) async {
    if (!(status?.control?.available ?? false)) return false;
    try {
      await api.roverSetObstacleCm(cm);
      obstacleStopCm = cm.clamp(5, 100);
      _notify();
      return true;
    } on ApiException {
      return false;
    }
  }

  // ------------------------------------------------------------------- switches

  Future<void> toggle(String key, bool value) async {
    _pendingSwitches[key] = value;
    _notify();
    try {
      await api.setSwitches({key: value});
      await _pollStatus();
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
    } finally {
      _pendingSwitches.remove(key);
      _notify();
    }
  }

  // -------------------------------------------------------------------- capture

  Future<void> capture() async {
    if (capturing) return;
    capturing = true;
    captureExpired = false;
    captureBytes = null;
    _notify();
    try {
      final id = await api.requestCapture();
      captureId = id;
      for (var i = 0; i < 40; i++) {
        await Future<void>.delayed(captureInterval);
        final st = await api.captureStatus(id);
        if (st == CaptureStatus.ready) {
          captureBytes = await api.captureImage(id);
          break;
        }
        if (st == CaptureStatus.expired) break;
      }
      if (captureBytes == null) captureExpired = true;
    } on ApiException {
      captureExpired = true;
    }
    capturing = false;
    _notify();
  }

  void clearCapture() {
    captureId = null;
    captureBytes = null;
    captureExpired = false;
    _notify();
  }
}
