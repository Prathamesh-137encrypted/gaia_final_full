import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'app/gaia_app.dart';
import 'services/api_client.dart';
import 'services/token_store.dart';
import 'state/app_settings.dart';
import 'state/session_controller.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);
  final settings = await AppSettings.load();

  late final SessionController session;
  final api = ApiClient(
    baseUrl: () => settings.baseUrl,
    tokenStore: SecureTokenStore(),
    onSessionExpired: () => session.expire(),
  );
  session = SessionController(api: api, settings: settings);

  runApp(GaiaApp(settings: settings, api: api, session: session));
}
