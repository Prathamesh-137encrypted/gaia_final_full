import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../core/theme/app_theme.dart';
import '../../l10n/app_localizations.dart';
import '../../services/gaia_api.dart';
import '../../state/chat_controller.dart';
import '../../state/diagnose_controller.dart';
import '../../state/home_controller.dart';
import '../../state/rover_controller.dart';
import '../admin/admin_pages.dart';
import '../ask/ask_page.dart';
import '../diagnose/diagnose_page.dart';
import '../home/home_page.dart';
import '../profile/profile_page.dart';
import '../rover/rover_page.dart';

/// Four tabs (Home, Ask, Diagnose, Rover); Profile and Admin live in the app bar.
class GaiaShell extends StatefulWidget {
  const GaiaShell({super.key, this.initialTab = 0});

  final int initialTab;

  @override
  State<GaiaShell> createState() => _GaiaShellState();
}

class _GaiaShellState extends State<GaiaShell> {
  late int _index = widget.initialTab;
  late final HomeController _home;
  late final ChatController _chat;
  late final DiagnoseController _diagnose;
  late final RoverController _rover;

  @override
  void initState() {
    super.initState();
    final api = context.read<GaiaApi>();
    _home = HomeController(api: api);
    _chat = ChatController(api: api);
    _diagnose = DiagnoseController(api: api);
    _rover = RoverController(
      api: api,
      onDanger: () {
        HapticFeedback.heavyImpact();
        SystemSound.play(SystemSoundType.alert);
      },
    );
  }

  @override
  void dispose() {
    _home.dispose();
    _chat.dispose();
    _diagnose.dispose();
    _rover.dispose();
    super.dispose();
  }

  void _go(int i) {
    if (i == _index) return;
    setState(() => _index = i);
  }

  Widget _page() => switch (_index) {
        0 => HomePage(onNavigate: _go),
        1 => const AskPage(),
        2 => const DiagnosePage(),
        _ => RoverPage(
            onUseForDiagnosis: (id, bytes) {
              _diagnose.useRoverCapture(id, bytes);
              _go(2);
            },
          ),
      };

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final titles = [l10n.appName, l10n.tabAsk, l10n.diagTitle, l10n.roverTitle];
    return MultiProvider(
      providers: [
        ChangeNotifierProvider.value(value: _home),
        ChangeNotifierProvider.value(value: _chat),
        ChangeNotifierProvider.value(value: _diagnose),
        ChangeNotifierProvider.value(value: _rover),
      ],
      child: Scaffold(
        appBar: AppBar(
          title: Text(titles[_index]),
          actions: [
            IconButton(
              key: const Key('open_profile'),
              tooltip: l10n.profileTitle,
              onPressed: () => Navigator.of(context)
                  .push(MaterialPageRoute<void>(builder: (_) => const ProfilePage())),
              icon: const Icon(Icons.account_circle_rounded),
            ),
            PopupMenuButton<String>(
              key: const Key('app_menu'),
              onSelected: (v) {
                if (v == 'admin') {
                  Navigator.of(context)
                      .push(MaterialPageRoute<void>(builder: (_) => const AdminFlow()));
                }
              },
              itemBuilder: (_) => [
                PopupMenuItem(
                  value: 'admin',
                  child: Row(
                    children: [
                      const Icon(Icons.admin_panel_settings_outlined),
                      const SizedBox(width: 12),
                      Text(l10n.admin),
                    ],
                  ),
                ),
              ],
            ),
          ],
        ),
        body: SafeArea(
          top: false,
          child: AnimatedSwitcher(
            duration: GaiaMotion.quick,
            child: KeyedSubtree(key: ValueKey(_index), child: _page()),
          ),
        ),
        bottomNavigationBar: NavigationBar(
          selectedIndex: _index,
          onDestinationSelected: _go,
          destinations: [
            NavigationDestination(
              icon: const Icon(Icons.home_outlined),
              selectedIcon: const Icon(Icons.home_rounded),
              label: l10n.tabHome,
            ),
            NavigationDestination(
              icon: const Icon(Icons.chat_bubble_outline_rounded),
              selectedIcon: const Icon(Icons.chat_bubble_rounded),
              label: l10n.tabAsk,
            ),
            NavigationDestination(
              icon: const Icon(Icons.document_scanner_outlined),
              selectedIcon: const Icon(Icons.document_scanner_rounded),
              label: l10n.tabDiagnose,
            ),
            NavigationDestination(
              icon: const Icon(Icons.smart_toy_outlined),
              selectedIcon: const Icon(Icons.smart_toy_rounded),
              label: l10n.tabRover,
            ),
          ],
        ),
      ),
    );
  }
}
