import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/account.dart';

const defaultBaseUrl = String.fromEnvironment(
  'GAIA_BASE_URL',
  defaultValue: 'http://10.0.2.2:8000',
);

/// Device-level preferences: language, theme and server address. After sign-in the language and
/// theme are overwritten from the profile (saved on the backend) and cached here.
class AppSettings extends ChangeNotifier {
  AppSettings({SharedPreferences? prefs}) : _prefs = prefs;

  final SharedPreferences? _prefs;
  String _locale = 'en';
  ThemeMode _themeMode = ThemeMode.system;
  String _baseUrl = defaultBaseUrl;

  String get locale => _locale;
  ThemeMode get themeMode => _themeMode;
  String get baseUrl => _baseUrl;

  String get themeName => switch (_themeMode) {
        ThemeMode.light => 'light',
        ThemeMode.dark => 'dark',
        ThemeMode.system => 'system',
      };

  static Future<AppSettings> load() async {
    SharedPreferences? prefs;
    try {
      prefs = await SharedPreferences.getInstance();
    } catch (_) {}
    final s = AppSettings(prefs: prefs);
    final p = prefs;
    if (p != null) {
      final l = p.getString('locale');
      if (l != null && supportedLanguages.contains(l)) s._locale = l;
      s._themeMode = themeFromName(p.getString('theme'));
      s._baseUrl = p.getString('base_url') ?? defaultBaseUrl;
    }
    return s;
  }

  static ThemeMode themeFromName(String? name) => switch (name) {
        'light' => ThemeMode.light,
        'dark' => ThemeMode.dark,
        _ => ThemeMode.system,
      };

  void setLocale(String code) {
    if (!supportedLanguages.contains(code) || code == _locale) return;
    _locale = code;
    _prefs?.setString('locale', code);
    notifyListeners();
  }

  void setThemeName(String name) {
    final mode = themeFromName(name);
    if (mode == _themeMode) return;
    _themeMode = mode;
    _prefs?.setString('theme', name);
    notifyListeners();
  }

  void setBaseUrl(String url) {
    final v = url.trim().replaceAll(RegExp(r'/+$'), '');
    if (v.isEmpty || v == _baseUrl) return;
    _baseUrl = v;
    _prefs?.setString('base_url', v);
    notifyListeners();
  }
}
