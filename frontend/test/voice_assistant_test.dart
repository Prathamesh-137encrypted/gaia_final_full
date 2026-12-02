import 'dart:async';
import 'dart:typed_data';
import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/obstacle_alert.dart';
import 'package:gaia_farm/core/narration/screen_narrator.dart';
import 'package:gaia_farm/features/shell/gaia_shell.dart';
import 'package:gaia_farm/l10n/app_localizations.dart';
import 'package:gaia_farm/models/chat.dart';
import 'package:gaia_farm/models/diagnosis.dart';
import 'package:gaia_farm/models/display.dart';
import 'package:gaia_farm/models/farm_data.dart';
import 'package:gaia_farm/services/api_exceptions.dart';
import 'package:gaia_farm/services/voice_player.dart';
import 'package:gaia_farm/state/chat_controller.dart';
import 'package:gaia_farm/state/diagnose_controller.dart';
import 'package:gaia_farm/state/home_controller.dart';
import 'package:gaia_farm/state/rover_controller.dart';

import 'support.dart';

class FakeVoicePlayer implements VoiceAudioPlayer {
  final StreamController<bool> _ctrl = StreamController<bool>.broadcast();
  final List<Uint8List> playCalls = [];
  int stopCalls = 0;

  @override
  Stream<bool> get playingStream => _ctrl.stream;

  @override
  Future<void> playWav(Uint8List bytes) async {
    playCalls.add(bytes);
    if (!_ctrl.isClosed) _ctrl.add(true);
  }

  void completePlayback() {
    if (!_ctrl.isClosed) _ctrl.add(false);
  }

  @override
  Future<void> stop() async {
    stopCalls++;
    if (!_ctrl.isClosed) _ctrl.add(false);
  }

  @override
  void dispose() {
    _ctrl.close();
  }
}

void main() {
  group('buildScreenNarration', () {
    test('narrates Home readings and notes in active locale', () {
      final api = FakeApi();
      final home = HomeController(api: api, refreshInterval: Duration.zero)
        ..data = HomeData.fromJson({
          'rover': {'online': true, 'last_seen': '2026-12-01T10:00:00Z'},
          'tiles': [
            {
              'sensor': 'temperature',
              'value': 29.0,
              'unit': '°C',
              'band': {'key': 'comfortable'},
            },
            {
              'sensor': 'soil_moisture',
              'value': 18.0,
              'unit': '%',
              'band': {'key': 'dry'},
            },
          ],
          'note': {
            'key': 'soil_dry',
            'params': {'value': 18},
          },
        });
      final chat = ChatController(api: api);
      final diagnose = DiagnoseController(api: api);
      final rover = RoverController(api: api);

      final en = lookupAppL10n(const Locale('en'));
      final textEn = buildScreenNarration(
        tabIndex: 0,
        l10n: en,
        home: home,
        chat: chat,
        diagnose: diagnose,
        rover: rover,
      );
      expect(textEn, contains('Rover online'));
      expect(textEn, contains('Soil is dry (18%)'));
      expect(textEn, contains('Temperature: 29.0°C (Comfortable)'));

      final mr = lookupAppL10n(const Locale('mr'));
      final textMr = buildScreenNarration(
        tabIndex: 0,
        l10n: mr,
        home: home,
        chat: chat,
        diagnose: diagnose,
        rover: rover,
      );
      expect(textMr, contains(mr.roverOnline));
      expect(textMr, contains(mr.sensorTemperature));

      home.dispose();
      chat.dispose();
      diagnose.dispose();
      rover.dispose();
    });

    test('narrates Ask reply without markdown noise and skips pending', () {
      final api = FakeApi();
      final home = HomeController(api: api, refreshInterval: Duration.zero);
      final chat = ChatController(api: api);
      final diagnose = DiagnoseController(api: api);
      final rover = RoverController(api: api);
      final l10n = lookupAppL10n(const Locale('en'));

      // Pending-only state yields empty narration.
      chat.messages.addAll([
        ChatMessage(role: 'user', text: 'How is moisture?'),
        ChatMessage(role: 'assistant', pending: true, stage: 'writing'),
      ]);
      expect(
        buildScreenNarration(
          tabIndex: 1,
          l10n: l10n,
          home: home,
          chat: chat,
          diagnose: diagnose,
          rover: rover,
        ),
        isEmpty,
      );

      // Completed assistant display block strips markdown & links.
      chat.messages.last
        ..pending = false
        ..response = const AgentResponse(
          status: 'ok',
          display: DisplayBlock(
            headline: '**Soil moisture** is steady at 42%',
            notes: ['See [farm guide](https://example.com) for details'],
            advice: 'Check drip lines tomorrow.',
          ),
        );
      final spoken = buildScreenNarration(
        tabIndex: 1,
        l10n: l10n,
        home: home,
        chat: chat,
        diagnose: diagnose,
        rover: rover,
      );
      expect(spoken, contains('Soil moisture is steady at 42%'));
      expect(spoken, contains('See farm guide for details'));
      expect(spoken, contains('Check drip lines tomorrow'));
      expect(spoken, isNot(contains('**')));
      expect(spoken, isNot(contains('https://')));

      home.dispose();
      chat.dispose();
      diagnose.dispose();
      rover.dispose();
    });

    test('narrates Diagnose and Rover states', () {
      final api = FakeApi();
      final home = HomeController(api: api, refreshInterval: Duration.zero);
      final chat = ChatController(api: api);
      final diagnose = DiagnoseController(api: api)
        ..current = Diagnosis.fromJson({
          'id': 'd1',
          'status': 'completed',
          'result': {
            'status': 'ok',
            'display': {
              'headline': 'Tomato early blight',
              'advice': 'Remove lower affected leaves.',
            },
            'visual': {
              'is_plant': true,
              'plant': 'Tomato',
              'health_status': 'unhealthy',
              'diagnosis': 'Concentric rings visible',
              'evidence': ['Dark leaf spots'],
              'severity': 'moderate',
            },
          },
        });
      final rover = RoverController(api: api)
        ..status = RoverStatus.fromJson({
          'online': true,
          'device_id': 'rover-01',
          'switches': {
            'soil': {'desired': true},
            'mq5': {'desired': false},
          },
        })
        ..alert = const ObstacleAlert(level: AlertLevel.danger, distanceCm: 14);
      final l10n = lookupAppL10n(const Locale('en'));

      final diagText = buildScreenNarration(
        tabIndex: 2,
        l10n: l10n,
        home: home,
        chat: chat,
        diagnose: diagnose,
        rover: rover,
      );
      expect(diagText, contains('Tomato early blight'));
      expect(diagText, contains('Unhealthy'));
      expect(diagText, contains('Dark leaf spots'));
      expect(diagText, contains('Moderate'));
      expect(diagText, contains('Remove lower affected leaves'));

      final roverText = buildScreenNarration(
        tabIndex: 3,
        l10n: l10n,
        home: home,
        chat: chat,
        diagnose: diagnose,
        rover: rover,
      );
      expect(roverText, contains('Rover online'));
      expect(roverText, contains('14 cm'));
      expect(roverText, contains('Soil probe: Yes'));
      expect(roverText, contains('Gas sensor MQ5: No'));

      home.dispose();
      chat.dispose();
      diagnose.dispose();
      rover.dispose();
    });
  });

  group('VoiceAssistantFab & GaiaShell', () {
    testWidgets('sits in bottom-right corner and responds to hover animation',
        (tester) async {
      final api = FakeApi();
      final player = FakeVoicePlayer();
      addTearDown(player.dispose);

      await tester.pumpWidget(
        wrapApp(
          GaiaShell(voicePlayer: player),
          api: api,
        ),
      );
      await tester.pump(const Duration(milliseconds: 100));

      final fabFinder = find.byKey(const Key('voice_assistant_fab'));
      expect(fabFinder, findsOneWidget);
      expect(find.byKey(const Key('voice_idle')), findsOneWidget);

      final viewSize = tester.view.physicalSize / tester.view.devicePixelRatio;
      final fabCenterHome = tester.getCenter(fabFinder);
      expect(fabCenterHome.dx, greaterThan(viewSize.width * 0.7));
      expect(fabCenterHome.dy, greaterThan(viewSize.height * 0.7));

      // Verify ambient levitation ticker advances without layout errors.
      await tester.pump(const Duration(milliseconds: 600));

      // Verify pointer hover scales the FAB up smoothly.
      AnimatedScale scaleWidget() => tester.widget<AnimatedScale>(
            find.descendant(
              of: fabFinder,
              matching: find.byType(AnimatedScale),
            ),
          );
      expect(scaleWidget().scale, 1.0);

      final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
      await mouse.addPointer(location: Offset.zero);
      addTearDown(mouse.removePointer);
      await mouse.moveTo(fabCenterHome);
      await tester.pump(const Duration(milliseconds: 50));
      expect(scaleWidget().scale, greaterThan(1.0));

      await mouse.moveTo(Offset.zero);
      await tester.pump(const Duration(milliseconds: 50));
      expect(scaleWidget().scale, 1.0);

      // Switching to Ask lifts the FAB above the composer send button.
      await tester.tap(find.text('Ask'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      final fabCenterAsk = tester.getCenter(fabFinder);
      final askSendCenter = tester.getCenter(find.byKey(const Key('ask_send')));
      expect(fabCenterAsk.dy, lessThan(askSendCenter.dy));
    });

    testWidgets(
        'calls backend TTS with screen data in active locale, plays/stops WAV, and stops on tab switch',
        (tester) async {
      final api = FakeApi()
        ..homeData = HomeData.fromJson({
          'rover': {'online': true},
          'tiles': [
            {
              'sensor': 'temperature',
              'value': 30.0,
              'unit': '°C',
              'band': {'key': 'hot'},
            },
          ],
          'note': {'key': 'all_good', 'params': {}},
        });
      final player = FakeVoicePlayer();
      addTearDown(player.dispose);

      await tester.pumpWidget(
        wrapApp(
          GaiaShell(voicePlayer: player, enableVoiceFloat: false),
          api: api,
          locale: const Locale('mr'),
        ),
      );
      await tester.pump(const Duration(milliseconds: 100));

      final fabFinder = find.byKey(const Key('voice_assistant_fab'));
      await tester.tap(fabFinder);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      expect(api.ttsCalls, hasLength(1));
      expect(api.ttsCalls.single.language, 'mr');
      expect(api.ttsCalls.single.text, contains('30.0°C'));
      expect(player.playCalls, hasLength(1));
      expect(find.byKey(const Key('voice_stop')), findsOneWidget);

      // Tapping while speaking stops narration.
      await tester.tap(fabFinder);
      await tester.pump(const Duration(milliseconds: 250));
      expect(player.stopCalls, 1);
      expect(find.byKey(const Key('voice_idle')), findsOneWidget);

      // Restarting speech and switching tabs stops active audio automatically.
      await tester.tap(fabFinder);
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.byKey(const Key('voice_stop')), findsOneWidget);

      await tester.tap(find.byIcon(Icons.document_scanner_outlined));
      await tester.pump(const Duration(milliseconds: 250));
      expect(player.stopCalls, 2);
      expect(find.byKey(const Key('voice_idle')), findsOneWidget);
    });

    testWidgets('shows friendly messages when screen has nothing to read or API fails',
        (tester) async {
      final api = FakeApi();
      final player = FakeVoicePlayer();
      addTearDown(player.dispose);

      // Start on empty Ask tab -> nothing to read aloud yet.
      await tester.pumpWidget(
        wrapApp(
          GaiaShell(
            initialTab: 1,
            voicePlayer: player,
            enableVoiceFloat: false,
          ),
          api: api,
        ),
      );
      await tester.pump(const Duration(milliseconds: 50));

      await tester.tap(find.byKey(const Key('voice_assistant_fab')));
      await tester.pump();
      expect(api.ttsCalls, isEmpty);
      expect(find.text('Nothing on screen to read aloud yet.'), findsOneWidget);

      // Switch to Home tab where data exists, and simulate 503 from backend.
      api.ttsError = const ApiException(ApiErrorKind.server, statusCode: 503);
      await tester.tap(find.byIcon(Icons.home_outlined));
      await tester.pump(const Duration(milliseconds: 100));

      await tester.tap(find.byKey(const Key('voice_assistant_fab')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(api.ttsCalls, hasLength(1));
      expect(player.playCalls, isEmpty);
      expect(find.text('Voice assistant is unavailable right now.'), findsOneWidget);
    });
  });
}
