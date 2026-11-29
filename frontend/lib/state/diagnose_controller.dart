import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/diagnosis.dart';
import '../services/api_exceptions.dart';
import '../services/gaia_api.dart';

/// Diagnose tab: pick or capture one photo, submit, poll until Agent B answers.
class DiagnoseController extends ChangeNotifier {
  DiagnoseController({
    required this.api,
    this.pollInterval = const Duration(seconds: 2),
    this.maxPolls = 120,
  });

  final GaiaApi api;
  final Duration pollInterval;
  final int maxPolls;

  Uint8List? imageBytes;
  String? imageName;
  int? captureRequestId;
  String cropHint = '';

  bool submitting = false;
  Diagnosis? current;
  List<Diagnosis> history = [];

  /// 'network' | 'generic' | 'timeout'
  String? error;

  bool _disposed = false;
  int _run = 0;

  bool get hasImage => imageBytes != null || captureRequestId != null;

  void setImage(Uint8List bytes, String name) {
    imageBytes = bytes;
    imageName = name;
    captureRequestId = null;
    current = null;
    error = null;
    _notify();
  }

  void useRoverCapture(int requestId, Uint8List? bytes) {
    captureRequestId = requestId;
    imageBytes = bytes;
    imageName = null;
    current = null;
    error = null;
    _notify();
  }

  void setCropHint(String v) => cropHint = v;

  void reset() {
    _run++;
    imageBytes = null;
    imageName = null;
    captureRequestId = null;
    current = null;
    submitting = false;
    error = null;
    _notify();
  }

  void open(Diagnosis d) {
    current = d;
    _notify();
  }

  Future<void> loadHistory() async {
    try {
      history = (await api.diagnoses()).take(8).toList();
      _notify();
    } on ApiException {
      // History is optional.
    }
  }

  Future<void> submit() async {
    if (!hasImage || submitting) return;
    final run = ++_run;
    submitting = true;
    error = null;
    current = null;
    _notify();
    try {
      final id = await api.createDiagnosis(
        imageBytes: captureRequestId == null ? imageBytes : null,
        imageName: imageName,
        captureRequestId: captureRequestId,
        cropHint: cropHint,
      );
      for (var i = 0; i < maxPolls; i++) {
        if (run != _run) return; // superseded by reset()
        final d = await api.diagnosis(id);
        current = d;
        _notify();
        if (d.isDone) break;
        await Future<void>.delayed(pollInterval);
      }
      if (current != null && !current!.isDone) error = 'timeout';
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
    }
    if (run == _run) {
      submitting = false;
      _notify();
      unawaited(loadHistory());
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _run++;
    super.dispose();
  }
}
