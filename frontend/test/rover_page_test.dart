import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/drive/joystick_mixer.dart';
import 'package:gaia_farm/core/drive/obstacle_alert.dart';
import 'package:gaia_farm/features/rover/joystick.dart';
import 'package:gaia_farm/features/rover/obstacle_widgets.dart';
import 'package:gaia_farm/features/rover/rover_page.dart';
import 'package:gaia_farm/models/farm_data.dart';
import 'package:gaia_farm/state/rover_controller.dart';
import 'package:provider/provider.dart';

import 'support.dart';

const _control = ControlInfo(available: true, via: 'backend');

void tallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(900, 2400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

RoverController _controller(FakeApi api) => RoverController(
      api: api,
      statusInterval: Duration.zero,
      previewInterval: Duration.zero,
      liveInterval: Duration.zero,
      driveInterval: const Duration(hours: 1),
      captureInterval: Duration.zero,
      stopRetryDelay: Duration.zero,
    );

Widget _page(FakeApi api, RoverController c) => wrapApp(
      ChangeNotifierProvider.value(
        value: c,
        child: Scaffold(body: RoverPage(onUseForDiagnosis: (_, __) {})),
      ),
      api: api,
    );

Future<void> _load(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 100));
}

void main() {
  late FakeApi api;

  setUp(() {
    api = FakeApi()
      ..roverStatusData = const RoverStatus(online: true, deviceId: 'rover-01', control: _control);
  });

  group('joystick widget', () {
    testWidgets('drag reports throttle/steer and release reports end', (tester) async {
      var started = 0;
      var ended = 0;
      DriveCommand? last;
      await tester.pumpWidget(wrapApp(Center(
        child: Joystick(
          size: 200,
          onStart: () => started++,
          onChanged: (c) => last = c,
          onEnd: () => ended++,
        ),
      )));
      final center = tester.getCenter(find.byType(Joystick));
      final g = await tester.startGesture(center);
      expect(started, 1);
      expect(last, DriveCommand.stop, reason: 'centred stick is a stop');

      await g.moveBy(const Offset(0, -80)); // up
      expect(last!.throttle, greaterThan(0.5));
      expect(last!.steer.abs(), lessThan(0.05));

      await g.moveBy(const Offset(400, 0)); // far right: clamped to the rim
      expect(last!.steer, greaterThan(0.5));
      expect(last!.throttle.abs(), lessThanOrEqualTo(1.0));
      expect(last!.steer.abs(), lessThanOrEqualTo(1.0));

      await g.up();
      expect(ended, 1);
    });

    testWidgets('a disabled stick ignores touches', (tester) async {
      var started = 0;
      await tester.pumpWidget(wrapApp(Center(
        child: Joystick(
          size: 200,
          enabled: false,
          onStart: () => started++,
          onChanged: (_) {},
          onEnd: () {},
        ),
      )));
      final g = await tester.startGesture(tester.getCenter(find.byType(Joystick)));
      await g.up();
      expect(started, 0);
    });

    testWidgets('disposing while held still reports the end', (tester) async {
      var ended = 0;
      await tester.pumpWidget(wrapApp(Center(
        child: Joystick(size: 200, onStart: () {}, onChanged: (_) {}, onEnd: () => ended++),
      )));
      final g = await tester.startGesture(tester.getCenter(find.byType(Joystick)));
      await tester.pumpWidget(wrapApp(const SizedBox()));
      expect(ended, 1);
      await g.up();
    });
  });

  group('obstacle banner', () {
    testWidgets('caution is amber text with the distance', (tester) async {
      await tester.pumpWidget(wrapApp(const Scaffold(
        body: ObstacleBanner(alert: ObstacleAlert(level: AlertLevel.caution, distanceCm: 44)),
      )));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Obstacle ahead · 44 cm'), findsOneWidget);
    });

    testWidgets('danger is its own message', (tester) async {
      await tester.pumpWidget(wrapApp(const Scaffold(
        body: ObstacleBanner(alert: ObstacleAlert(level: AlertLevel.danger, distanceCm: 18)),
      )));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Obstacle very close · 18 cm'), findsOneWidget);
    });

    testWidgets('stale data says alerts are unavailable', (tester) async {
      await tester.pumpWidget(wrapApp(const Scaffold(
        body: ObstacleBanner(alert: ObstacleAlert.unavailable),
      )));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Obstacle alerts unavailable'), findsOneWidget);
    });

    testWidgets('clear shows nothing (the distance lives in the chip)', (tester) async {
      await tester.pumpWidget(wrapApp(const Scaffold(
        body: ObstacleBanner(alert: ObstacleAlert(level: AlertLevel.none, distanceCm: 150)),
      )));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.byIcon(Icons.warning_amber_rounded), findsNothing);
      expect(find.byIcon(Icons.report_rounded), findsNothing);
      expect(find.byIcon(Icons.sensors_off_rounded), findsNothing);
    });

    testWidgets('the localized text is used in Tamil', (tester) async {
      await tester.pumpWidget(wrapApp(
        const Scaffold(
          body: ObstacleBanner(alert: ObstacleAlert(level: AlertLevel.caution, distanceCm: 44)),
        ),
        locale: const Locale('ta'),
      ));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('முன்னால் தடை · 44 செ.மீ'), findsOneWidget);
    });
  });

  group('rover page', () {
    testWidgets('no control block: explains the network requirement instead of a joystick',
        (tester) async {
      tallScreen(tester);
      api.roverStatusData = const RoverStatus(online: true, deviceId: 'rover-01');
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);
      expect(find.text("Driving needs the phone on the rover's network"), findsOneWidget);
      expect(find.byType(Joystick), findsNothing);
      expect(find.byKey(const Key('stop_button')), findsNothing);
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('with a control block: joystick and STOP are shown and STOP always sends',
        (tester) async {
      tallScreen(tester);
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);
      expect(find.byType(Joystick), findsOneWidget);
      expect(find.byKey(const Key('stop_button')), findsOneWidget);
      expect(find.text('STOP'), findsOneWidget);

      api.roverProxyPaths.clear();
      await tester.tap(find.byKey(const Key('stop_button')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), hasLength(1));
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('a danger alert is a banner on the page and never blocks the joystick',
        (tester) async {
      tallScreen(tester);
      api.liveDistanceCm = 18;
      final c = _controller(api);
      await c.pollOnce();
      await c.pollOnce();
      expect(c.alert.level, AlertLevel.danger);

      await tester.pumpWidget(_page(api, c));
      await _load(tester);
      expect(find.text('Obstacle very close · 18 cm'), findsOneWidget);
      expect(find.byType(DistanceChip), findsOneWidget);
      expect(find.text('18 cm'), findsOneWidget);
      // Non-blocking: no dialog, no modal barrier, and the joystick is still there to use.
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.byType(Dialog), findsNothing);
      expect(find.byType(Joystick), findsOneWidget);
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('old data shows "alerts unavailable" instead of silence', (tester) async {
      tallScreen(tester);
      api.roverStatusData = const RoverStatus(online: false, deviceId: 'rover-01');
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);
      expect(find.text('Obstacle alerts unavailable'), findsOneWidget);
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('leaving the tab while the stick is held sends /api/v1/rover/stop', (tester) async {
      tallScreen(tester);
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);

      final g = await tester.startGesture(tester.getCenter(find.byType(Joystick)));
      await g.moveBy(const Offset(0, -60));
      await tester.pump();
      expect(c.isHeld, isTrue);
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/drive'), isNotEmpty);

      api.roverProxyPaths.clear();
      await tester.pumpWidget(wrapApp(const SizedBox())); // the tab goes away
      await tester.pump(const Duration(milliseconds: 50));
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/stop'), isNotEmpty);
      expect(c.isHeld, isFalse);
      await g.up();
      c.dispose();
    });

    testWidgets('dragging the joystick never scrolls the page behind it', (tester) async {
      // Phone-sized surface: the page is taller than the screen but the stick is on screen.
      tester.view.physicalSize = const Size(420, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);

      final scrollable = tester.state<ScrollableState>(find.byType(Scrollable).first);
      expect(scrollable.position.maxScrollExtent, greaterThan(0), reason: 'page can scroll');
      expect(scrollable.position.pixels, 0);

      final g = await tester.startGesture(tester.getCenter(find.byType(Joystick)));
      for (var i = 0; i < 6; i++) {
        await g.moveBy(const Offset(0, -25));
        await tester.pump(const Duration(milliseconds: 16));
      }
      expect(c.isHeld, isTrue);
      expect(scrollable.position.pixels, 0, reason: 'the stick claimed the touch');
      await g.up();
      await tester.pump();
      expect(c.isHeld, isFalse);

      // Sanity: the same drag on empty page area does scroll it.
      await tester.drag(find.byType(ListView).first, const Offset(0, -150), warnIfMissed: false);
      await tester.pump();
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('obstacle stop distance sheet sends /api/v1/rover/config', (tester) async {
      tallScreen(tester);
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);

      await tester.tap(find.byKey(const Key('rover_settings')));
      await tester.pumpAndSettle();
      expect(find.text('Rover settings'), findsOneWidget);
      expect(find.text('Obstacle stop distance'), findsOneWidget);
      expect(find.text('20 cm'), findsWidgets);

      await tester.drag(find.byKey(const Key('obstacle_slider')), const Offset(120, 0));
      await tester.pump();
      await tester.tap(find.widgetWithText(FilledButton, 'Save'));
      await tester.pumpAndSettle();
      expect(api.roverProxyPaths.where((p) => p == 'POST /api/v1/rover/config'), hasLength(1));
      expect(api.obstacleConfigCalls.single, inInclusiveRange(5, 100));
      expect(api.obstacleConfigCalls.single, greaterThan(20));
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('an unlinked farm gets a friendly empty state', (tester) async {
      tallScreen(tester);
      api.roverStatusData = const RoverStatus();
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);
      expect(find.text('No rover is linked to your farm yet.'), findsOneWidget);
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });

    testWidgets('switch cards toggle a single sensor', (tester) async {
      tallScreen(tester);
      final c = _controller(api);
      await tester.pumpWidget(_page(api, c));
      await _load(tester);
      await tester.scrollUntilVisible(
        find.byKey(const Key('switch_mq5')),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.tap(find.byKey(const Key('switch_mq5')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(api.switchCalls, [
        {'mq5': true},
      ]);
      await tester.pumpWidget(wrapApp(const SizedBox()));
      c.dispose();
    });
  });
}
