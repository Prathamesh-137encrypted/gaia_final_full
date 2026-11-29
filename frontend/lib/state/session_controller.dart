import 'package:flutter/foundation.dart';

import '../models/account.dart';
import '../services/api_exceptions.dart';
import '../services/gaia_api.dart';
import 'app_settings.dart';

enum AuthStatus { unknown, signedOut, signedIn }

/// Who is signed in. Owns the profile and pushes its language/theme into [AppSettings].
class SessionController extends ChangeNotifier {
  SessionController({required this.api, required this.settings});

  final GaiaApi api;
  final AppSettings settings;

  AuthStatus _status = AuthStatus.unknown;
  Profile? _profile;

  AuthStatus get status => _status;
  Profile? get profile => _profile;
  User? get user => _profile?.user;
  Farm get farm => _profile?.farm ?? const Farm();

  /// Restores a saved session on launch.
  Future<void> bootstrap() async {
    if (!await api.hasSession()) {
      _status = AuthStatus.signedOut;
      notifyListeners();
      return;
    }
    try {
      await _loadProfile();
      _status = AuthStatus.signedIn;
    } on ApiException catch (e) {
      // Offline at launch keeps the saved session; any other failure drops back to sign-in.
      _status = e.isNetwork ? AuthStatus.signedIn : AuthStatus.signedOut;
    }
    notifyListeners();
  }

  Future<void> _loadProfile() async {
    final p = await api.me();
    _applyProfile(p);
  }

  void _applyProfile(Profile p) {
    _profile = p;
    settings.setLocale(p.user.language);
    settings.setThemeName(p.user.theme);
  }

  Future<void> signIn(String identifier, String password) async {
    final r = await api.login(identifier: identifier, password: password);
    await onAuthenticated(r);
  }

  /// Called after sign-in or after onboarding completes.
  Future<void> onAuthenticated(AuthResult result) async {
    _profile = Profile(user: result.user, farm: const Farm());
    settings.setLocale(result.user.language);
    try {
      await _loadProfile();
    } on ApiException {
      // Farm details can load later; the user is already authenticated.
    }
    _status = AuthStatus.signedIn;
    notifyListeners();
  }

  Future<void> signOut() async {
    await api.signOut();
    _profile = null;
    _status = AuthStatus.signedOut;
    notifyListeners();
  }

  /// The refresh token stopped working: return to sign-in.
  void expire() {
    if (_status == AuthStatus.signedOut) return;
    _profile = null;
    _status = AuthStatus.signedOut;
    notifyListeners();
  }

  Future<void> setLanguage(String code) async {
    settings.setLocale(code);
    await _save(() => api.updateMe(language: code));
  }

  Future<void> setTheme(String name) async {
    settings.setThemeName(name);
    await _save(() => api.updateMe(theme: name));
  }

  Future<void> saveFarm({String? name, String? state, String? district}) async {
    final p = await api.updateMe(farm: {
      if (name != null) 'name': name,
      if (state != null) 'state': state,
      if (district != null) 'district': district,
    });
    _profile = p;
    notifyListeners();
  }

  Future<void> _save(Future<Profile> Function() call) async {
    try {
      _profile = await call();
      notifyListeners();
    } on ApiException {
      // The local choice still applies; it syncs on the next successful save.
    }
  }
}
