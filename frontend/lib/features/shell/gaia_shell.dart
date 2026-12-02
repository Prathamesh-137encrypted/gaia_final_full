import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../core/narration/screen_narrator.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../core/widgets/voice_assistant_fab.dart';
import '../../l10n/app_localizations.dart';
import '../../services/api_exceptions.dart';
import '../../services/gaia_api.dart';
import '../../services/voice_player.dart';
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
  const GaiaShell({
    super.key,
    this.initialTab = 0,
    this.voicePlayer,
    this.enableVoiceFloat = true,
  });

  final int initialTab;
  final VoiceAudioPlayer? voicePlayer;
  final bool enableVoiceFloat;

  @override
  State<GaiaShell> createState() => _GaiaShellState();
}

class _GaiaShellState extends State<GaiaShell> {
  late int _index = widget.initialTab;
  late final HomeController _home;
  late final ChatController _chat;
  late final DiagnoseController _diagnose;
  late final RoverController _rover;
  late final VoiceAudioPlayer _voicePlayer =
      widget.voicePlayer ?? AudioplayersVoicePlayer();
  StreamSubscription<bool>? _voiceSub;
  bool _voiceBusy = false;
  bool _voiceSpeaking = false;
  int _voiceToken = 0;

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
    _voiceSub = _voicePlayer.playingStream.listen((playing) {
      if (!mounted) return;
      if (_voiceSpeaking != playing) {
        setState(() => _voiceSpeaking = playing);
      }
    });
  }

  @override
  void dispose() {
    _voiceToken++;
    _voiceSub?.cancel();
    if (widget.voicePlayer == null) {
      _voicePlayer.dispose();
    } else {
      unawaited(_voicePlayer.stop());
    }
    _home.dispose();
    _chat.dispose();
    _diagnose.dispose();
    _rover.dispose();
    super.dispose();
  }

  void _stopVoice() {
    _voiceToken++;
    if (_voiceBusy || _voiceSpeaking) {
      setState(() {
        _voiceBusy = false;
        _voiceSpeaking = false;
      });
    }
    unawaited(_voicePlayer.stop());
  }

  Future<void> _toggleVoice() async {
    if (_voiceBusy || _voiceSpeaking) {
      _stopVoice();
      return;
    }
    final l10n = AppL10n.of(context);
    final text = buildScreenNarration(
      tabIndex: _index,
      l10n: l10n,
      home: _home,
      chat: _chat,
      diagnose: _diagnose,
      rover: _rover,
    );
    if (text.isEmpty) {
      showError(context, l10n.voiceNothingToRead);
      return;
    }
    final token = ++_voiceToken;
    final language = Localizations.localeOf(context).languageCode;
    final api = context.read<GaiaApi>();
    setState(() => _voiceBusy = true);
    try {
      final wav = await api.synthesizeSpeech(text: text, language: language);
      if (!mounted || token != _voiceToken) return;
      setState(() {
        _voiceBusy = false;
        _voiceSpeaking = true;
      });
      await _voicePlayer.playWav(wav);
    } on ApiException {
      if (!mounted || token != _voiceToken) return;
      setState(() {
        _voiceBusy = false;
        _voiceSpeaking = false;
      });
      showError(context, l10n.voiceUnavailable);
    } catch (_) {
      if (!mounted || token != _voiceToken) return;
      setState(() {
        _voiceBusy = false;
        _voiceSpeaking = false;
      });
      showError(context, l10n.voiceUnavailable);
    }
  }

  void _go(int i) {
    if (i == _index) return;
    _stopVoice();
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
          child: Stack(
            fit: StackFit.expand,
            children: [
              AnimatedSwitcher(
                duration: GaiaMotion.quick,
                child: KeyedSubtree(key: ValueKey(_index), child: _page()),
              ),
              AnimatedPositioned(
                duration: GaiaMotion.standard,
                curve: Curves.easeOutCubic,
                right: GaiaSpacing.md,
                bottom: _index == 1 ? 84 : GaiaSpacing.md,
                child: VoiceAssistantFab(
                  busy: _voiceBusy,
                  speaking: _voiceSpeaking,
                  tooltip: _voiceSpeaking ? l10n.voiceStop : l10n.voiceListen,
                  ambientFloat: widget.enableVoiceFloat,
                  onPressed: _toggleVoice,
                ),
              ),
            ],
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
