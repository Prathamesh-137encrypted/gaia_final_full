import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/account.dart';
import '../services/api_exceptions.dart';
import '../services/gaia_api.dart';

enum OnboardingStage { waiting, otp, credentials, rejected, expired }

/// Sign-up and password-reset share one flow:
/// request -> waiting for admin approval (polled) -> OTP -> username/password.
class OnboardingController extends ChangeNotifier {
  OnboardingController({
    required this.api,
    this.isReset = false,
    this.pollInterval = const Duration(seconds: 3),
  });

  final GaiaApi api;
  final bool isReset;

  /// [Duration.zero] disables the timer (tests call [poll] themselves).
  final Duration pollInterval;

  String? requestId;
  String? setupToken;
  OnboardingStage stage = OnboardingStage.waiting;
  bool busy = false;

  /// Machine key for the last failure: 'otpWrong' | 'network' | 'generic' | 'taken'.
  String? error;

  Timer? _timer;
  bool _disposed = false;

  Future<bool> startSignup({
    required String name,
    required String phone,
    required String language,
  }) =>
      _start(() => api.signupRequest(name: name, phone: phone, language: language));

  Future<bool> startReset(String phone) => _start(() => api.resetRequest(phone));

  Future<bool> _start(Future<SignupRequest> Function() call) async {
    busy = true;
    error = null;
    notifyListeners();
    try {
      final r = await call();
      requestId = r.requestId;
      _applyStatus(r.status);
      busy = false;
      notifyListeners();
      startPolling();
      return true;
    } on ApiException catch (e) {
      busy = false;
      error = _errorKey(e);
      notifyListeners();
      return false;
    }
  }

  void startPolling() {
    _timer?.cancel();
    if (pollInterval == Duration.zero || stage != OnboardingStage.waiting) return;
    _timer = Timer.periodic(pollInterval, (_) => poll());
  }

  void stopPolling() {
    _timer?.cancel();
    _timer = null;
  }

  /// One status check; moves to the OTP step as soon as the admin has sent the code.
  Future<void> poll() async {
    final id = requestId;
    if (id == null || stage != OnboardingStage.waiting) return;
    try {
      final r = await api.signupStatus(id);
      _applyStatus(r.status);
      if (stage != OnboardingStage.waiting) stopPolling();
      if (!_disposed) notifyListeners();
    } on ApiException {
      // Transient network problems are retried on the next tick.
    }
  }

  void _applyStatus(RequestStatus status) {
    stage = switch (status) {
      RequestStatus.sent => OnboardingStage.otp,
      RequestStatus.verified => OnboardingStage.credentials,
      RequestStatus.rejected => OnboardingStage.rejected,
      RequestStatus.expired => OnboardingStage.expired,
      RequestStatus.pending => OnboardingStage.waiting,
    };
  }

  Future<bool> submitOtp(String otp) async {
    final id = requestId;
    if (id == null) return false;
    busy = true;
    error = null;
    notifyListeners();
    try {
      setupToken = await api.verifyOtp(requestId: id, otp: otp.trim());
      stage = OnboardingStage.credentials;
      busy = false;
      notifyListeners();
      return true;
    } on ApiException catch (e) {
      busy = false;
      error = e.kind == ApiErrorKind.conflict || e.kind == ApiErrorKind.unauthorized
          ? 'otpWrong'
          : _errorKey(e);
      if (e.kind == ApiErrorKind.notFound) {
        stage = OnboardingStage.expired;
      }
      notifyListeners();
      return false;
    }
  }

  Future<AuthResult?> finish({required String username, required String password}) async {
    final token = setupToken;
    if (token == null) return null;
    busy = true;
    error = null;
    notifyListeners();
    try {
      final r = await api.complete(setupToken: token, username: username, password: password);
      busy = false;
      notifyListeners();
      return r;
    } on ApiException catch (e) {
      busy = false;
      error = e.kind == ApiErrorKind.conflict ? 'taken' : _errorKey(e);
      notifyListeners();
      return null;
    }
  }

  String _errorKey(ApiException e) => e.isNetwork ? 'network' : 'generic';

  @override
  void dispose() {
    _disposed = true;
    stopPolling();
    super.dispose();
  }
}
