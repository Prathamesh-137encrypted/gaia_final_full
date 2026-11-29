import 'package:flutter/material.dart';

abstract final class GaiaSpacing {
  static const xs = 6.0;
  static const sm = 10.0;
  static const md = 16.0;
  static const lg = 22.0;
  static const xl = 28.0;
}

abstract final class GaiaRadius {
  static const card = 22.0;
  static const control = 16.0;
  static const pill = 40.0;
}

abstract final class GaiaMotion {
  static const quick = Duration(milliseconds: 200);
  static const standard = Duration(milliseconds: 340);
}

/// Colours that Material's scheme doesn't cover: status tones, coverage strip, sensor tints.
@immutable
class GaiaPalette extends ThemeExtension<GaiaPalette> {
  const GaiaPalette({
    required this.ok,
    required this.warn,
    required this.bad,
    required this.info,
    required this.amber,
    required this.canvas,
    required this.card,
    required this.line,
    required this.muted,
    required this.coverageRecorded,
    required this.coverageOff,
    required this.coverageNoReading,
    required this.coverageOffline,
    required this.coverageUnknown,
  });

  final Color ok;
  final Color warn;
  final Color bad;
  final Color info;
  final Color amber;
  final Color canvas;
  final Color card;
  final Color line;
  final Color muted;
  final Color coverageRecorded;
  final Color coverageOff;
  final Color coverageNoReading;
  final Color coverageOffline;
  final Color coverageUnknown;

  static const light = GaiaPalette(
    ok: Color(0xFF1F7A4D),
    warn: Color(0xFFD98E1F),
    bad: Color(0xFFC2432F),
    info: Color(0xFF2F7DA8),
    amber: Color(0xFFE8A33D),
    canvas: Color(0xFFF4F7F0),
    card: Color(0xFFFFFFFF),
    line: Color(0xFFE3EBE2),
    muted: Color(0xFF6B7D72),
    coverageRecorded: Color(0xFF3FA66B),
    coverageOff: Color(0xFF9AA8A0),
    coverageNoReading: Color(0xFFE8A33D),
    coverageOffline: Color(0xFFD9675A),
    coverageUnknown: Color(0xFFD5DDD7),
  );

  static const dark = GaiaPalette(
    ok: Color(0xFF5CC28A),
    warn: Color(0xFFF0B24D),
    bad: Color(0xFFEF7B6A),
    info: Color(0xFF6DB6DD),
    amber: Color(0xFFF0B24D),
    canvas: Color(0xFF0E1A14),
    card: Color(0xFF17261E),
    line: Color(0xFF263A2F),
    muted: Color(0xFF8DA397),
    coverageRecorded: Color(0xFF4FB87D),
    coverageOff: Color(0xFF6C7C73),
    coverageNoReading: Color(0xFFF0B24D),
    coverageOffline: Color(0xFFE5766A),
    coverageUnknown: Color(0xFF3A4A41),
  );

  Color tone(String tone) => switch (tone) {
        'ok' => ok,
        'warn' => warn,
        'bad' => bad,
        _ => info,
      };

  @override
  GaiaPalette copyWith() => this;

  @override
  GaiaPalette lerp(ThemeExtension<GaiaPalette>? other, double t) => this;
}

extension GaiaTheme on BuildContext {
  GaiaPalette get palette => Theme.of(this).extension<GaiaPalette>() ?? GaiaPalette.light;
  ColorScheme get scheme => Theme.of(this).colorScheme;
  TextTheme get text => Theme.of(this).textTheme;
}

abstract final class AppTheme {
  static const _seed = Color(0xFF1F7A4D);

  static ThemeData light() => _build(Brightness.light);
  static ThemeData dark() => _build(Brightness.dark);

  static ThemeData _build(Brightness brightness) {
    final isDark = brightness == Brightness.dark;
    final p = isDark ? GaiaPalette.dark : GaiaPalette.light;
    final scheme = ColorScheme.fromSeed(
      seedColor: _seed,
      brightness: brightness,
    ).copyWith(
      primary: isDark ? const Color(0xFF5CC28A) : _seed,
      onPrimary: isDark ? const Color(0xFF05301B) : Colors.white,
      secondary: p.amber,
      surface: p.card,
      surfaceContainerHighest: isDark ? const Color(0xFF1F3227) : const Color(0xFFE9F0E8),
      outlineVariant: p.line,
    );

    final base = ThemeData(
      useMaterial3: true,
      brightness: brightness,
      colorScheme: scheme,
      scaffoldBackgroundColor: p.canvas,
      extensions: [p],
    );

    return base.copyWith(
      textTheme: base.textTheme.copyWith(
        headlineSmall: base.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
        titleLarge: base.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
        titleMedium: base.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600),
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: p.canvas,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleTextStyle: base.textTheme.titleLarge?.copyWith(
          color: scheme.onSurface,
          fontWeight: FontWeight.w800,
        ),
      ),
      cardTheme: CardThemeData(
        color: p.card,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(GaiaRadius.card),
          side: BorderSide(color: p.line),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: p.card,
        contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(GaiaRadius.control),
          borderSide: BorderSide(color: p.line),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(GaiaRadius.control),
          borderSide: BorderSide(color: p.line),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(GaiaRadius.control),
          borderSide: BorderSide(color: scheme.primary, width: 1.6),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size.fromHeight(54),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(GaiaRadius.control)),
          textStyle: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size.fromHeight(50),
          side: BorderSide(color: p.line),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(GaiaRadius.control)),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          minimumSize: const Size(48, 44),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(GaiaRadius.control)),
        ),
      ),
      chipTheme: base.chipTheme.copyWith(
        shape: const StadiumBorder(),
        side: BorderSide(color: p.line),
        backgroundColor: p.card,
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: p.card,
        surfaceTintColor: Colors.transparent,
        indicatorColor: scheme.primary.withValues(alpha: isDark ? 0.28 : 0.14),
        height: 70,
        labelTextStyle: WidgetStatePropertyAll(
          base.textTheme.labelMedium?.copyWith(fontWeight: FontWeight.w600),
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: p.card,
        surfaceTintColor: Colors.transparent,
        showDragHandle: true,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
        ),
      ),
      dividerTheme: DividerThemeData(color: p.line, space: 1),
    );
  }
}
