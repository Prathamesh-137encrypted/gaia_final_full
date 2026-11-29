import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:provider/provider.dart';

import '../core/theme/app_theme.dart';
import '../features/auth/sign_in_screen.dart';
import '../features/shell/gaia_shell.dart';
import '../l10n/app_localizations.dart';
import '../services/gaia_api.dart';
import '../state/app_settings.dart';
import '../state/session_controller.dart';

/// App root: wires settings, API and session, and switches splash / sign-in / shell.
class GaiaApp extends StatefulWidget {
  const GaiaApp({
    super.key,
    required this.settings,
    required this.api,
    required this.session,
  });

  final AppSettings settings;
  final GaiaApi api;
  final SessionController session;

  @override
  State<GaiaApp> createState() => _GaiaAppState();
}

class _GaiaAppState extends State<GaiaApp> {
  final _navigatorKey = GlobalKey<NavigatorState>();

  @override
  void initState() {
    super.initState();
    widget.session.addListener(_onSessionChanged);
    if (widget.session.status == AuthStatus.unknown) widget.session.bootstrap();
  }

  /// Signing out (or an expired refresh token) closes any screens pushed above the root.
  void _onSessionChanged() {
    if (widget.session.status == AuthStatus.signedOut) {
      _navigatorKey.currentState?.popUntil((r) => r.isFirst);
    }
  }

  @override
  void dispose() {
    widget.session.removeListener(_onSessionChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider.value(value: widget.settings),
        Provider<GaiaApi>.value(value: widget.api),
        ChangeNotifierProvider.value(value: widget.session),
      ],
      child: Consumer<AppSettings>(
        builder: (context, settings, _) => MaterialApp(
          navigatorKey: _navigatorKey,
          debugShowCheckedModeBanner: false,
          title: 'GAIA',
          theme: AppTheme.light(),
          darkTheme: AppTheme.dark(),
          themeMode: settings.themeMode,
          locale: Locale(settings.locale),
          supportedLocales: AppL10n.supportedLocales,
          localizationsDelegates: const [
            AppL10n.delegate,
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          home: const RootGate(),
        ),
      ),
    );
  }
}

class RootGate extends StatelessWidget {
  const RootGate({super.key});

  @override
  Widget build(BuildContext context) {
    final status = context.select<SessionController, AuthStatus>((s) => s.status);
    return AnimatedSwitcher(
      duration: GaiaMotion.standard,
      child: switch (status) {
        AuthStatus.unknown => const _Splash(key: ValueKey('splash')),
        AuthStatus.signedOut => const SignInScreen(key: ValueKey('signin')),
        AuthStatus.signedIn => const GaiaShell(key: ValueKey('shell')),
      },
    );
  }
}

class _Splash extends StatelessWidget {
  const _Splash({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = context.scheme;
    return Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 96,
              height: 96,
              decoration: BoxDecoration(
                color: scheme.primary,
                borderRadius: BorderRadius.circular(32),
              ),
              child: Icon(Icons.eco_rounded, size: 54, color: scheme.onPrimary),
            ),
            const SizedBox(height: GaiaSpacing.lg),
            Text('GAIA', style: context.text.headlineMedium?.copyWith(letterSpacing: 3)),
            const SizedBox(height: GaiaSpacing.lg),
            const SizedBox(
              width: 120,
              child: ClipRRect(
                borderRadius: BorderRadius.all(Radius.circular(8)),
                child: LinearProgressIndicator(minHeight: 5),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
