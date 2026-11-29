import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/widgets/charts.dart';
import 'package:gaia_farm/core/widgets/details_sheet.dart';
import 'package:gaia_farm/core/widgets/display_view.dart';
import 'package:gaia_farm/features/admin/admin_pages.dart';
import 'package:gaia_farm/features/ask/ask_page.dart';
import 'package:gaia_farm/features/auth/auth_widgets.dart';
import 'package:gaia_farm/features/auth/sign_in_screen.dart';
import 'package:gaia_farm/features/auth/sign_up_screen.dart';
import 'package:gaia_farm/features/diagnose/diagnose_page.dart';
import 'package:gaia_farm/features/home/home_page.dart';
import 'package:gaia_farm/models/account.dart';
import 'package:gaia_farm/models/admin.dart';
import 'package:gaia_farm/models/chat.dart';
import 'package:gaia_farm/models/diagnosis.dart';
import 'package:gaia_farm/models/display.dart';
import 'package:gaia_farm/models/farm_data.dart';
import 'package:gaia_farm/state/app_settings.dart';
import 'package:gaia_farm/state/chat_controller.dart';
import 'package:gaia_farm/state/home_controller.dart';
import 'package:provider/provider.dart';

import 'support.dart';

void tallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(900, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

void main() {
  group('sign-in', () {
    testWidgets('empty fields show validation and do not call the API', (tester) async {
      tallScreen(tester);
      final api = FakeApi();
      await tester.pumpWidget(wrapApp(const SignInScreen(), api: api));
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pump();
      expect(find.text('Required'), findsNWidgets(2));
      expect(api.lastLoginIdentifier, isNull);
    });

    testWidgets('a username is sent as typed', (tester) async {
      tallScreen(tester);
      final api = FakeApi();
      await tester.pumpWidget(wrapApp(const SignInScreen(), api: api));
      await tester.enterText(find.byKey(const Key('identifier')), 'ravi_p');
      await tester.enterText(find.byKey(const Key('password')), 'secret123');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(api.lastLoginIdentifier, 'ravi_p');
      expect(api.lastLoginPassword, 'secret123');
    });

    testWidgets('a phone number is normalised to E.164', (tester) async {
      tallScreen(tester);
      final api = FakeApi();
      await tester.pumpWidget(wrapApp(const SignInScreen(), api: api));
      await tester.enterText(find.byKey(const Key('identifier')), '98765 43210');
      await tester.enterText(find.byKey(const Key('password')), 'secret123');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(api.lastLoginIdentifier, '+919876543210');
    });

    testWidgets('wrong credentials show one generic message', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..loginFails = true;
      await tester.pumpWidget(wrapApp(const SignInScreen(), api: api));
      await tester.enterText(find.byKey(const Key('identifier')), 'ravi_p');
      await tester.enterText(find.byKey(const Key('password')), 'badbadbad');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text('Wrong username/phone or password'), findsOneWidget);
    });

    testWidgets('renders in Hindi when the locale is hi', (tester) async {
      tallScreen(tester);
      await tester.pumpWidget(wrapApp(const SignInScreen(), locale: const Locale('hi')));
      expect(find.text('साइन इन'), findsWidgets);
      expect(find.text('पासवर्ड भूल गए?'), findsOneWidget);
    });
  });

  group('sign-up flow with a fake API', () {
    testWidgets('form -> waiting -> OTP -> credentials -> account', (tester) async {
      tallScreen(tester);
      // First poll still pending (the waiting screen is visible), the second one is "sent".
      final api = FakeApi()..statusSequence = [RequestStatus.pending, RequestStatus.sent];
      final settings = AppSettings();
      await tester.pumpWidget(wrapApp(
        const SignUpScreen(pollInterval: Duration(milliseconds: 300)),
        api: api,
        settings: settings,
      ));

      // Validation first.
      await tester.tap(find.widgetWithText(FilledButton, 'Create account'));
      await tester.pump();
      expect(find.text('Required'), findsOneWidget);
      expect(find.text('Enter a valid phone number'), findsOneWidget);

      // The language picker shows all five native names and applies live.
      for (final name in languageNativeNames.values) {
        expect(find.text(name), findsOneWidget);
      }
      await tester.tap(find.text('मराठी'));
      await tester.pump();
      expect(settings.locale, 'mr');
      await tester.tap(find.text('English'));
      await tester.pump();

      await tester.enterText(find.byKey(const Key('name')), 'Ravi Patil');
      await tester.enterText(find.byKey(const Key('phone')), '9876543210');
      await tester.tap(find.widgetWithText(FilledButton, 'Create account'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(api.lastSignup, (name: 'Ravi Patil', phone: '+919876543210', language: 'en'));
      expect(find.text('Waiting for approval'), findsWidgets);

      // The next poll sees status "sent" and the OTP step appears.
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.byKey(const Key('otp')), findsOneWidget);

      // A wrong code shows an error and stays on the step.
      await tester.enterText(find.byKey(const Key('otp')), '000000');
      await tester.tap(find.widgetWithText(FilledButton, 'Verify'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Wrong code. Try again.'), findsOneWidget);

      // The right code opens the credentials step.
      await tester.enterText(find.byKey(const Key('otp')), '123456');
      await tester.tap(find.widgetWithText(FilledButton, 'Verify'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(api.lastOtp, '123456');
      expect(find.byKey(const Key('username')), findsOneWidget);

      // Username rules: must start with a letter.
      await tester.enterText(find.byKey(const Key('username')), '1ravi');
      await tester.enterText(find.byKey(const Key('new_password')), 'longenough1');
      await tester.enterText(find.byKey(const Key('confirm_password')), 'longenough1');
      await tester.tap(find.widgetWithText(FilledButton, 'Create account').last);
      await tester.pump();
      expect(find.text('Start with a letter, 3–24 letters, digits or _'), findsOneWidget);
      expect(api.lastComplete, isNull);

      // A valid username is checked live, then the account is created.
      await tester.enterText(find.byKey(const Key('username')), 'ravi_p');
      await tester.pump(const Duration(milliseconds: 600));
      expect(find.text('Username is available'), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, 'Create account').last);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(api.lastComplete, (username: 'ravi_p', password: 'longenough1'));
    });

    testWidgets('mismatched passwords are rejected', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..statusSequence = [RequestStatus.verified];
      await tester.pumpWidget(wrapApp(
        const SignUpScreen(pollInterval: Duration(milliseconds: 50)),
        api: api,
      ));
      await tester.enterText(find.byKey(const Key('name')), 'Ravi Patil');
      await tester.enterText(find.byKey(const Key('phone')), '9876543210');
      await tester.tap(find.widgetWithText(FilledButton, 'Create account'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 150));
      expect(find.byKey(const Key('username')), findsOneWidget);
      await tester.enterText(find.byKey(const Key('username')), 'ravi_p');
      await tester.enterText(find.byKey(const Key('new_password')), 'longenough1');
      await tester.enterText(find.byKey(const Key('confirm_password')), 'different12');
      await tester.pump(const Duration(milliseconds: 600));
      await tester.tap(find.widgetWithText(FilledButton, 'Create account').last);
      await tester.pump();
      expect(find.text("Passwords don't match"), findsOneWidget);
      expect(api.lastComplete, isNull);
    });
  });

  group('display block', () {
    testWidgets('shows at most 3 notes and 2 charts, badges and advice', (tester) async {
      tallScreen(tester);
      final spec = ChartSpec(
        id: 'c',
        type: ChartType.line,
        title: 'Humidity',
        sensor: 'humidity',
        unit: '%',
        points: [
          ChartPoint(t: DateTime(2026, 11, 28, 7, 0), v: 64),
          ChartPoint(t: DateTime(2026, 11, 28, 7, 5), v: 70),
        ],
      );
      final display = DisplayBlock(
        headline: 'Soil moisture averaged 40.7%',
        notes: const ['n1', 'n2', 'n3', 'n4', 'n5'],
        charts: [spec, spec, spec],
        badges: const ['farm_data', 'partial'],
        advice: 'Irrigate within two days.',
        followUps: const ['What about humidity?'],
      );
      var detailsTapped = false;
      String? followUp;
      await tester.pumpWidget(wrapApp(Scaffold(
        body: SingleChildScrollView(
          child: DisplayView(
            display: display,
            onDetails: () => detailsTapped = true,
            onFollowUp: (v) => followUp = v,
          ),
        ),
      )));
      await tester.pump(const Duration(milliseconds: 100));

      expect(find.text('Soil moisture averaged 40.7%'), findsOneWidget);
      expect(find.text('n1'), findsOneWidget);
      expect(find.text('n3'), findsOneWidget);
      expect(find.text('n4'), findsNothing);
      expect(find.text('n5'), findsNothing);
      expect(find.byType(SpecChart), findsNWidgets(2));
      expect(find.text('Farm data'), findsOneWidget);
      expect(find.text('Partial'), findsOneWidget);
      expect(find.text('Irrigate within two days.'), findsOneWidget);

      await tester.tap(find.text('What about humidity?'));
      expect(followUp, 'What about humidity?');
      await tester.tap(find.text('Details'));
      expect(detailsTapped, isTrue);
    });

    testWidgets('Details sheet holds the verbose data, collapsed by section', (tester) async {
      const details = ResponseDetails(
        trace: [
          TraceStep(callId: 'tc_1', tool: 'farm_telemetry_query', status: 'ok', ms: 42),
        ],
        providerName: 'llamacpp',
        providerModel: 'qwen3-vl-4b',
        latencyMs: 2300,
        warnings: ['translation_unavailable'],
      );
      await tester.pumpWidget(wrapApp(Builder(
        builder: (context) => Scaffold(
          body: Center(
            child: FilledButton(
              onPressed: () => showDetailsSheet(
                context,
                sections: responseSections(
                  context,
                  answerText: 'The full answer text.',
                  details: details,
                  observations: const [
                    Observation(
                      id: 'o1',
                      sensor: 'soil_moisture',
                      stat: 'mean',
                      value: 40.7333,
                      unit: '%',
                      count: 6,
                      basis: 'raw',
                    ),
                  ],
                  raw: const {'status': 'ok'},
                ),
              ),
              child: const Text('open'),
            ),
          ),
        ),
      )));
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();

      expect(find.text('Full answer'), findsOneWidget);
      expect(find.text('The full answer text.'), findsOneWidget, reason: 'first section open');
      expect(find.text('farm_telemetry_query'), findsNothing, reason: 'tools collapsed');

      await tester.tap(find.text('Tools used'));
      await tester.pumpAndSettle();
      expect(find.text('farm_telemetry_query'), findsOneWidget);
      expect(find.textContaining('42 ms'), findsOneWidget);

      await tester.tap(find.text('Numbers'));
      await tester.pumpAndSettle();
      expect(find.textContaining('n=6'), findsOneWidget);
    });
  });

  group('charts', () {
    testWidgets('coverage strip shows a legend only for statuses present', (tester) async {
      final t = DateTime(2026, 11, 28, 7);
      await tester.pumpWidget(wrapApp(Scaffold(
        body: CoverageStrip(segments: [
          CoverageSegment(start: t, end: t.add(const Duration(minutes: 5)), status: CoverageStatus.off),
          CoverageSegment(
            start: t.add(const Duration(minutes: 5)),
            end: t.add(const Duration(minutes: 10)),
            status: CoverageStatus.recorded,
          ),
          CoverageSegment(
            start: t.add(const Duration(minutes: 10)),
            end: t.add(const Duration(minutes: 15)),
            status: CoverageStatus.offline,
          ),
        ]),
      )));
      expect(find.text('Switched off'), findsOneWidget);
      expect(find.text('Recorded'), findsOneWidget);
      expect(find.text('Offline'), findsOneWidget);
      expect(find.text('No reading'), findsNothing);
    });

    testWidgets('bar and gauge specs build', (tester) async {
      final t = DateTime(2026, 11, 28, 7);
      await tester.pumpWidget(wrapApp(Scaffold(
        body: ListView(
          children: [
            SpecChart(
              spec: ChartSpec(
                id: 'b',
                type: ChartType.bar,
                title: 'Counts',
                points: [
                  ChartPoint(t: t, v: 3),
                  ChartPoint(t: t.add(const Duration(hours: 1)), v: 5),
                ],
              ),
            ),
            const SpecChart(
              spec: ChartSpec(
                id: 'g',
                type: ChartType.gauge,
                title: 'Soil',
                sensor: 'soil_moisture',
                unit: '%',
                value: 40.7,
                bandLabel: 'adequate',
              ),
            ),
          ],
        ),
      )));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Counts'), findsOneWidget);
      expect(find.text('40.7%'), findsOneWidget);
      expect(find.text('adequate'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  group('home', () {
    final home = HomeData(
      rover: const RoverBrief(online: true, deviceId: 'rover-01'),
      tiles: [
        SensorTile(
          sensor: 'humidity',
          value: 66,
          unit: '%',
          band: const Band(key: 'humid', tone: 'info'),
          trend: [
            ChartPoint(t: DateTime(2026, 11, 28, 7), v: 64),
            ChartPoint(t: DateTime(2026, 11, 28, 8), v: 66),
          ],
        ),
        const SensorTile(
          sensor: 'soil_moisture',
          value: 22.04,
          unit: '%',
          band: Band(key: 'dry', tone: 'warn'),
        ),
      ],
      note: const HomeNote(key: 'soil_dry', params: {'value': 22}),
    );

    testWidgets('shows tiles, band chips and the localized note', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..homeData = home;
      await tester.pumpWidget(wrapApp(
        ChangeNotifierProvider(
          create: (_) => HomeController(api: api, refreshInterval: Duration.zero),
          child: HomePage(onNavigate: (_) {}),
        ),
        api: api,
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      expect(find.text('66%'), findsOneWidget);
      expect(find.text('22.0%'), findsOneWidget);
      expect(find.text('Humid'), findsOneWidget);
      expect(find.text('Dry'), findsOneWidget);
      expect(find.text('Soil is dry (22%). Irrigation may be needed soon.'), findsOneWidget);
      expect(find.text('Rover online'), findsOneWidget);
    });

    testWidgets('the same data renders in Marathi', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..homeData = home;
      await tester.pumpWidget(wrapApp(
        ChangeNotifierProvider(
          create: (_) => HomeController(api: api, refreshInterval: Duration.zero),
          child: HomePage(onNavigate: (_) {}),
        ),
        api: api,
        locale: const Locale('mr'),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('रोव्हर सुरू आहे'), findsOneWidget);
      expect(find.text('कोरडी'), findsOneWidget);
      expect(find.text('माती कोरडी आहे (22%). लवकरच सिंचन लागू शकते.'), findsOneWidget);
    });

    testWidgets('an empty farm shows a friendly empty state', (tester) async {
      tallScreen(tester);
      final api = FakeApi();
      await tester.pumpWidget(wrapApp(
        ChangeNotifierProvider(
          create: (_) => HomeController(api: api, refreshInterval: Duration.zero),
          child: HomePage(onNavigate: (_) {}),
        ),
        api: api,
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('No readings yet'), findsOneWidget);
    });
  });

  group('ask', () {
    final response = AgentResponse.fromJson({
      'status': 'ok',
      'display': {
        'headline': 'Soil moisture averaged 40.7% yesterday',
        'notes': ['Range 38.5–42.5%', 'Humidity rose', 'Six readings', 'extra note'],
        'badges': ['farm_data'],
        'advice': 'Irrigate soon.',
      },
      'answer_text': 'Full explanation text',
      'details': {'provider': {'name': 'llamacpp', 'model': 'qwen'}},
    });

    testWidgets('streams stages then renders the display block with Details', (tester) async {
      tallScreen(tester);
      final api = FakeApi()
        ..chatEvents = [
          const ChatSessionEvent('s1'),
          const ChatStageEvent('querying', 'x'),
          ChatFinalEvent(response),
        ];
      final chat = ChatController(api: api);
      await tester.pumpWidget(wrapApp(
        ChangeNotifierProvider.value(value: chat, child: const Scaffold(body: AskPage())),
        api: api,
      ));
      expect(find.text('Ask GAIA anything'), findsOneWidget);

      await tester.enterText(find.byKey(const Key('ask_input')), 'How was my soil moisture?');
      await tester.tap(find.byKey(const Key('ask_send')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      expect(find.text('How was my soil moisture?'), findsOneWidget);
      expect(find.text('Soil moisture averaged 40.7% yesterday'), findsOneWidget);
      expect(find.text('Range 38.5–42.5%'), findsOneWidget);
      expect(find.text('extra note'), findsNothing, reason: 'at most 3 notes');
      expect(find.text('Farm data'), findsOneWidget);
      expect(chat.sessionId, 's1');

      await tester.tap(find.text('Details'));
      await tester.pumpAndSettle();
      expect(find.text('Full explanation text'), findsOneWidget);
    });

    testWidgets('an unavailable assistant shows a calm message, not a stack trace', (tester) async {
      tallScreen(tester);
      final api = FakeApi()
        ..chatEvents = [
          ChatFinalEvent(AgentResponse.fromJson({'status': 'unavailable', 'reason': 'text_llm_unavailable'})),
        ];
      final chat = ChatController(api: api);
      await tester.pumpWidget(wrapApp(
        ChangeNotifierProvider.value(value: chat, child: const Scaffold(body: AskPage())),
        api: api,
      ));
      await tester.enterText(find.byKey(const Key('ask_input')), 'hello');
      await tester.tap(find.byKey(const Key('ask_send')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('The assistant is unavailable right now.'), findsOneWidget);
    });
  });

  group('diagnosis card', () {
    Diagnosis make({double confidence = 0.72, bool plant = true}) => Diagnosis(
          id: 'd1',
          status: DiagnosisStatus.completed,
          result: DiagnosisResult.fromJson({
            'status': 'ok',
            'display': {
              'headline': 'Tomato — possible early blight',
              'charts': [
                {
                  'id': 'c1',
                  'type': 'line',
                  'title': 'Humidity',
                  'sensor': 'humidity',
                  'points': [
                    {'t': '2026-11-28T01:30:00Z', 'v': 80},
                    {'t': '2026-11-28T02:30:00Z', 'v': 85},
                  ],
                },
              ],
            },
            'visual': {
              'is_plant': plant,
              'plant': 'Tomato',
              'health_status': 'unhealthy',
              'evidence': ['Brown rings on lower leaves', 'Yellow halo', 'Spots spreading', 'ignored fourth'],
              'severity': 'moderate',
              'confidence': confidence,
            },
          }),
        );

    testWidgets('shows plant, status, rough confidence, 3 evidence bullets and context', (tester) async {
      tallScreen(tester);
      await tester.pumpWidget(wrapApp(Scaffold(
        body: SingleChildScrollView(child: DiagnosisCard(diagnosis: make())),
      )));
      await tester.pump(const Duration(milliseconds: 100));

      expect(find.text('Tomato — possible early blight'), findsOneWidget);
      expect(find.text('Unhealthy'), findsOneWidget);
      expect(find.text('Moderate'), findsOneWidget);
      expect(find.text('Rough confidence'), findsOneWidget);
      expect(find.text('72%'), findsOneWidget);
      expect(find.text('Uncalibrated indicator'), findsOneWidget);
      expect(find.text('Brown rings on lower leaves'), findsOneWidget);
      expect(find.text('Spots spreading'), findsOneWidget);
      expect(find.text('ignored fourth'), findsNothing);
      expect(find.text('Farm conditions'), findsOneWidget);
      expect(find.text('Conditions are context only. They do not prove the cause.'), findsOneWidget);
      expect(find.text('A possibility, not a certainty. Confirm with an expert.'), findsOneWidget);
      expect(find.text('Details'), findsOneWidget);
    });

    testWidgets('a non-plant photo and a failed run get friendly states', (tester) async {
      tallScreen(tester);
      await tester.pumpWidget(wrapApp(Scaffold(
        body: SingleChildScrollView(child: DiagnosisCard(diagnosis: make(plant: false))),
      )));
      expect(find.text("This doesn't look like a plant photo."), findsOneWidget);

      await tester.pumpWidget(wrapApp(const Scaffold(
        body: SingleChildScrollView(
          child: DiagnosisCard(diagnosis: Diagnosis(id: 'x', status: DiagnosisStatus.failed)),
        ),
      )));
      expect(find.text('The diagnosis failed. Try another photo.'), findsOneWidget);
    });
  });

  group('admin', () {
    final request = AdminRequest(
      id: 'r1',
      name: 'Meena Jadhav',
      phone: '+919876543210',
      purpose: 'signup',
      status: RequestStatus.pending,
      createdAt: DateTime(2026, 11, 28, 9),
    );

    testWidgets('wrong admin credentials are rejected', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..adminLoginFails = true;
      await tester.pumpWidget(wrapApp(AdminFlow(openUrl: (_) async => true), api: api));
      await tester.enterText(find.byKey(const Key('admin_user')), 'admin');
      await tester.enterText(find.byKey(const Key('admin_pass')), 'nope');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Wrong username/phone or password'), findsOneWidget);
      expect(find.text('Active users'), findsNothing);
    });

    testWidgets('dashboard shows stats; Send OTP opens the SMS app prefilled', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..adminRequestList = [request];
      final opened = <Uri>[];
      await tester.pumpWidget(wrapApp(
        AdminFlow(openUrl: (uri) async {
          opened.add(uri);
          return true;
        }),
        api: api,
      ));
      await tester.enterText(find.byKey(const Key('admin_user')), 'admin');
      await tester.enterText(find.byKey(const Key('admin_pass')), 'secret');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pumpAndSettle();

      expect(find.text('Active users'), findsOneWidget);
      expect(find.text('4'), findsOneWidget);
      expect(find.text('Meena Jadhav'), findsOneWidget);
      expect(find.text('Send OTP'), findsOneWidget);

      await tester.tap(find.byKey(const Key('send_otp_r1')));
      await tester.pumpAndSettle();

      expect(api.adminActions, contains('send:r1'));
      expect(opened, hasLength(1));
      expect(opened.single.scheme, 'sms');
      expect(opened.single.path, '+919876543210');
      expect(opened.single.queryParameters['body'], contains('123456'));
      expect(find.text('SMS app opened. Tap send there.'), findsOneWidget);
      expect(find.text('Resend OTP'), findsOneWidget);
    });

    testWidgets('an SMS app that cannot be opened is reported', (tester) async {
      tallScreen(tester);
      final api = FakeApi()..adminRequestList = [request];
      await tester.pumpWidget(wrapApp(AdminFlow(openUrl: (_) async => false), api: api));
      await tester.enterText(find.byKey(const Key('admin_user')), 'admin');
      await tester.enterText(find.byKey(const Key('admin_pass')), 'secret');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('send_otp_r1')));
      await tester.pumpAndSettle();
      expect(find.text('Could not open the SMS app.'), findsOneWidget);
    });

    testWidgets('register rover shows both keys masked until revealed, with copy buttons',
        (tester) async {
      tallScreen(tester);
      final api = FakeApi()
        ..adminUserList = const [
          AdminUser(
            id: 'u1',
            name: 'Ravi Patil',
            username: 'ravi_p',
            phone: '+919876543210',
            status: 'active',
          ),
        ];
      await tester.pumpWidget(wrapApp(AdminFlow(openUrl: (_) async => true), api: api));
      await tester.enterText(find.byKey(const Key('admin_user')), 'admin');
      await tester.enterText(find.byKey(const Key('admin_pass')), 'secret');
      await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Rovers'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('register_rover')));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('rover_owner')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Ravi Patil · @ravi_p').last);
      await tester.pumpAndSettle();
      await tester.tap(find.descendant(
        of: find.byType(BottomSheet),
        matching: find.widgetWithText(FilledButton, 'Register rover'),
      ));
      await tester.pumpAndSettle();

      expect(find.text('rover-01'), findsOneWidget);
      expect(find.text('devkey'), findsNothing, reason: 'masked by default');
      expect(find.text('ctlkey'), findsNothing, reason: 'masked by default');
      expect(find.byIcon(Icons.copy_rounded), findsNWidgets(2));
      expect(find.text('Shown only once. Copy it into the rover firmware.'), findsOneWidget);

      await tester.tap(find.byIcon(Icons.visibility_rounded).first);
      await tester.pump();
      expect(find.text('devkey'), findsOneWidget);
      expect(find.text('ctlkey'), findsNothing);
      await tester.tap(find.byIcon(Icons.visibility_rounded).first);
      await tester.pump();
      expect(find.text('ctlkey'), findsOneWidget);
    });
  });

  group('shared widgets', () {
    testWidgets('language picker lists five native names', (tester) async {
      String? picked;
      await tester.pumpWidget(wrapApp(Scaffold(
        body: LanguagePicker(value: 'en', onChanged: (v) => picked = v),
      )));
      await tester.tap(find.text('தமிழ்'));
      expect(picked, 'ta');
      await tester.tap(find.text('ಕನ್ನಡ'));
      expect(picked, 'kn');
    });
  });
}
