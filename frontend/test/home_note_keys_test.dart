import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/l10n_ext.dart';
import 'package:gaia_farm/l10n/app_localizations.dart';
import 'package:gaia_farm/models/farm_data.dart';

/// Integration regression: the Home "today" note keys the BACKEND really emits (backend/app/api/home.py)
/// must all render in every language. Before this test existed the app ignored `gas_high` and
/// `no_recent_data`, so those notes were silently hidden.
void main() {
  const backendNotes = [
    HomeNote(key: 'gas_high', params: {'sensor': 'mq5', 'value': 640}),
    HomeNote(key: 'soil_dry', params: {'value': 21.5}),
    HomeNote(key: 'humidity_high', params: {'value': 88.0}),
    HomeNote(key: 'heat', params: {'value': 39.2}),
    HomeNote(key: 'all_good'),
    HomeNote(key: 'no_recent_data'),
  ];

  for (final code in ['en', 'hi', 'mr', 'ta', 'kn']) {
    test('every backend Home note key renders in $code', () async {
      final l10n = await AppL10n.delegate.load(Locale(code));
      for (final n in backendNotes) {
        final text = l10n.noteText(n);
        expect(text, isNotNull, reason: '$code: key ${n.key} is not rendered');
        expect(text!.trim(), isNotEmpty, reason: '$code: key ${n.key} renders empty');
      }
    });
  }

  test('an unknown key is still hidden (null), never shown raw', () async {
    final l10n = await AppL10n.delegate.load(const Locale('en'));
    expect(l10n.noteText(const HomeNote(key: 'something_new')), isNull);
  });
}
