import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/farm_data.dart';
import '../services/api_exceptions.dart';
import '../services/gaia_api.dart';

/// Home tab data: rover brief, sensor tiles and the one "today" note.
class HomeController extends ChangeNotifier {
  HomeController({required this.api, this.refreshInterval = const Duration(seconds: 30)});

  final GaiaApi api;
  final Duration refreshInterval;

  HomeData? data;

  /// True until the first load finishes, so the first build shows the skeleton without
  /// anyone having to notify during build.
  bool loading = true;

  /// 'network' | 'generic' when the first load failed.
  String? error;

  Timer? _timer;
  bool _disposed = false;

  void start() {
    load();
    _timer?.cancel();
    if (refreshInterval != Duration.zero) {
      _timer = Timer.periodic(refreshInterval, (_) => load(silent: true));
    }
  }

  void stop() {
    _timer?.cancel();
    _timer = null;
  }

  Future<void> load({bool silent = false}) async {
    if (!silent && data == null && !loading) {
      // A retry after an error: show the skeleton again.
      loading = true;
      error = null;
      notifyListeners();
    }
    try {
      data = await api.home();
      error = null;
    } on ApiException catch (e) {
      // Keep showing old data on a failed refresh; only surface an error when there is none.
      if (data == null) error = e.isNetwork ? 'network' : 'generic';
    }
    loading = false;
    if (!_disposed) notifyListeners();
  }

  Future<void> addNote(String text) async {
    await api.addNote(text.trim());
    await load(silent: true);
  }

  @override
  void dispose() {
    _disposed = true;
    stop();
    super.dispose();
  }
}
