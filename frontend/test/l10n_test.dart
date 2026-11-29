import 'dart:convert';
import 'dart:io';
import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/l10n/app_localizations.dart';
import 'package:gaia_farm/models/account.dart';

Map<String, dynamic> _arb(String code) =>
    jsonDecode(File('lib/l10n/app_$code.arb').readAsStringSync()) as Map<String, dynamic>;

Set<String> _keys(Map<String, dynamic> arb) =>
    arb.keys.where((k) => !k.startsWith('@')).toSet();

Set<String> _placeholders(String text) =>
    RegExp(r'\{(\w+)\}').allMatches(text).map((m) => m.group(1)!).toSet();

void main() {
  final en = _arb('en');
  final codes = ['hi', 'mr', 'ta', 'kn'];

  test('every supported language has an ARB file', () {
    for (final code in supportedLanguages) {
      expect(File('lib/l10n/app_$code.arb').existsSync(), isTrue, reason: code);
    }
    expect(AppL10n.supportedLocales.map((l) => l.languageCode).toSet(), supportedLanguages.toSet());
  });

  for (final code in codes) {
    test('$code has exactly the same keys as English', () {
      final other = _arb(code);
      final missing = _keys(en).difference(_keys(other));
      final extra = _keys(other).difference(_keys(en));
      expect(missing, isEmpty, reason: '$code is missing keys');
      expect(extra, isEmpty, reason: '$code has keys English does not');
    });

    test('$code keeps the same {placeholders} as English and no empty strings', () {
      final other = _arb(code);
      for (final k in _keys(en)) {
        final value = other[k];
        expect(value, isA<String>(), reason: '$code.$k');
        expect((value as String).trim(), isNotEmpty, reason: '$code.$k is empty');
        expect(
          _placeholders(value),
          _placeholders(en[k] as String),
          reason: '$code.$k placeholders differ',
        );
      }
    });
  }

  test('translations are real (non-Latin script) for the Indic languages', () {
    final patterns = {
      'hi': RegExp(r'[ऀ-ॿ]'),
      'mr': RegExp(r'[ऀ-ॿ]'),
      'ta': RegExp(r'[஀-௿]'),
      'kn': RegExp(r'[ಀ-೿]'),
    };
    for (final code in codes) {
      final other = _arb(code);
      for (final k in ['signIn', 'tabHome', 'driveNeedsNetwork', 'obstacleUnavailable', 'sendOtp']) {
        expect(patterns[code]!.hasMatch(other[k] as String), isTrue, reason: '$code.$k');
      }
    }
  });

  test('ICU placeholders render in every locale', () async {
    for (final code in supportedLanguages) {
      final l10n = await AppL10n.delegate.load(Locale(code));
      expect(l10n.obstacleAhead(42), contains('42'), reason: code);
      expect(l10n.obstacleDanger(18), contains('18'), reason: code);
      expect(l10n.warmingUp(30), contains('30'), reason: code);
      expect(l10n.noteSoilDry('22'), contains('22'), reason: code);
    }
  });
}
