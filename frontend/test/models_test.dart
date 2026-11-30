import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/core/validators.dart';
import 'package:gaia_farm/models/admin.dart';
import 'package:gaia_farm/models/chat.dart';
import 'package:gaia_farm/models/diagnosis.dart';
import 'package:gaia_farm/models/display.dart';
import 'package:gaia_farm/models/farm_data.dart';
import 'package:gaia_farm/services/api_client.dart';
import 'package:gaia_farm/services/sse_parser.dart';

void main() {
  group('DisplayBlock', () {
    test('keeps at most 3 notes, 2 charts and 2 follow-ups', () {
      final d = DisplayBlock.fromJson({
        'headline': 'Soil moisture averaged 40.7% yesterday',
        'notes': ['a', 'b', 'c', 'd', 'e'],
        'charts': [
          for (var i = 0; i < 4; i++)
            {
              'id': 'c$i',
              'type': 'line',
              'title': 'T$i',
              'points': [
                {'t': '2026-11-28T01:30:00Z', 'v': 1.0},
              ],
            },
        ],
        'badges': ['farm_data'],
        'advice': 'Irrigate soon.',
        'follow_ups': ['x', 'y', 'z'],
      });
      expect(d.notes, ['a', 'b', 'c']);
      expect(d.charts, hasLength(2));
      expect(d.followUps, ['x', 'y']);
      expect(d.badges, ['farm_data']);
      expect(d.advice, 'Irrigate soon.');
      expect(d.isEmpty, isFalse);
    });

    test('drops charts that carry no data and tolerates missing fields', () {
      final d = DisplayBlock.fromJson({
        'charts': [
          {'id': 'empty', 'type': 'line', 'title': 'x', 'points': []},
        ],
      });
      expect(d.charts, isEmpty);
      expect(d.isEmpty, isTrue);
      expect(DisplayBlock.fromJson(null).isEmpty, isTrue);
    });
  });

  group('ChartSpec', () {
    test('line chart with min/max points', () {
      final c = ChartSpec.fromJson({
        'id': 'c1',
        'type': 'line',
        'title': 'Humidity',
        'sensor': 'humidity',
        'unit': '%',
        'source_call': 'tc_2',
        'points': [
          {'t': '2026-11-28T01:30:00Z', 'v': 64.4, 'min': 63, 'max': 66},
          {'t': '2026-11-28T01:35:00Z', 'v': 70, 'min': 69, 'max': 71},
        ],
      });
      expect(c.type, ChartType.line);
      expect(c.sensor, 'humidity');
      expect(c.sourceCall, 'tc_2');
      expect(c.points, hasLength(2));
      expect(c.points.first.v, 64.4);
      expect(c.points.first.min, 63.0);
      expect(c.points.last.max, 71.0);
      expect(c.hasData, isTrue);
    });

    test('series points may use mean instead of v', () {
      final c = ChartSpec.fromJson({
        'type': 'bar',
        'points': [
          {'t': '2026-11-28T01:30:00Z', 'mean': 5},
        ],
      });
      expect(c.type, ChartType.bar);
      expect(c.points.single.v, 5.0);
    });

    test('coverage segments map every status', () {
      final c = ChartSpec.fromJson({
        'type': 'coverage',
        'segments': [
          for (final s in ['recorded', 'off', 'no_reading', 'offline', 'unknown', 'weird'])
            {'start': '2026-11-28T01:30:00Z', 'end': '2026-11-28T01:35:00Z', 'status': s},
        ],
      });
      expect(c.segments.map((s) => s.status), [
        CoverageStatus.recorded,
        CoverageStatus.off,
        CoverageStatus.noReading,
        CoverageStatus.offline,
        CoverageStatus.unknown,
        CoverageStatus.unknown,
      ]);
    });

    test('gauge accepts a band label string or a band map', () {
      final a = ChartSpec.fromJson({'type': 'gauge', 'value': 40.7, 'band': 'adequate'});
      expect(a.bandLabel, 'adequate');
      expect(a.value, 40.7);
      final b = ChartSpec.fromJson({
        'type': 'gauge',
        'value': 12,
        'band': {'label': 'dry', 'min': 0, 'max': 25},
      });
      expect(b.bandLabel, 'dry');
      expect(b.rangeMin, 0.0);
      expect(b.rangeMax, 25.0);
    });
  });

  group('AgentResponse', () {
    final json = {
      'status': 'partial',
      'reason': 'text_llm_unavailable',
      'display': {'headline': 'H', 'notes': ['n1']},
      'observations': [
        {
          'id': 'o1',
          'sensor': 'soil_moisture',
          'stat': 'mean',
          'value': 40.7333,
          'unit': '%',
          'count': 6,
          'basis': 'raw',
        },
      ],
      'coverage': [
        {'sensor': 'mq2', 'status': 'off', 'readings': 0, 'expected': 0},
      ],
      'sources': [
        {'id': 's1', 'kind': 'policy', 'title': 'PM-KISAN', 'url': 'https://pmkisan.gov.in', 'domain': 'pmkisan.gov.in'},
      ],
      'answer_text': 'Full text',
      'details': {
        'trace': [
          {'call_id': 'tc_1', 'tool': 'farm_telemetry_query', 'status': 'ok', 'ms': 42, 'args': {'sensor': 'soil_moisture'}},
        ],
        'provider': {'name': 'llamacpp', 'model': 'qwen3-vl', 'fallback_used': true, 'reason': 'down'},
        'planner': {'groups': ['farm']},
        'latency_ms': 1234,
        'warnings': ['w'],
        'english_message': 'q',
        'english_answer': 'a',
      },
      'session_id': 'sess1',
      'message_id': 'm1',
    };

    test('maps status, observations, coverage, sources and details', () {
      final r = AgentResponse.fromJson(json);
      expect(r.isPartial, isTrue);
      expect(r.isUnavailable, isFalse);
      expect(r.observations.single.value, 40.7333);
      expect(r.observations.single.count, 6);
      expect(r.coverage.single.status, CoverageStatus.off);
      expect(r.sources.single.domain, 'pmkisan.gov.in');
      expect(r.answerText, 'Full text');
      expect(r.details.trace.single.tool, 'farm_telemetry_query');
      expect(r.details.trace.single.ms, 42);
      expect(r.details.fallbackUsed, isTrue);
      expect(r.details.providerModel, 'qwen3-vl');
      expect(r.details.plannerGroups, ['farm']);
      expect(r.details.latencyMs, 1234);
      expect(r.details.englishAnswer, 'a');
      expect(r.sessionId, 'sess1');
    });

    test('unavailable and error statuses are flagged', () {
      expect(AgentResponse.fromJson({'status': 'unavailable'}).isUnavailable, isTrue);
      expect(AgentResponse.fromJson({'status': 'error'}).isUnavailable, isTrue);
      expect(AgentResponse.fromJson({}).status, 'ok');
    });

    test('history messages rebuild an assistant response from stored display', () {
      final m = ChatMessage.fromJson({
        'role': 'assistant',
        'content': 'Full text',
        'display': {'headline': 'H', 'notes': ['n1', 'n2']},
        'meta': {'status': 'ok'},
      });
      expect(m.isUser, isFalse);
      expect(m.response!.display.headline, 'H');
      expect(m.response!.display.notes, hasLength(2));
      expect(ChatMessage.fromJson({'role': 'user', 'content': 'hi'}).text, 'hi');
    });
  });

  group('DiagnosisResult', () {
    test('caps evidence at 3 and clamps confidence to 0..1', () {
      final d = Diagnosis.fromJson({
        'id': 'd1',
        'status': 'completed',
        'result': {
          'status': 'ok',
          'display': {'headline': 'Tomato — possible early blight'},
          'visual': {
            'is_plant': true,
            'plant': 'Tomato',
            'health_status': 'unhealthy',
            'evidence': ['a', 'b', 'c', 'd'],
            'severity': 'moderate',
            'confidence': 1.7,
          },
          'environment': {
            'observations': [],
            'note': 'context only',
          },
        },
      });
      expect(d.isDone, isTrue);
      expect(d.result!.visual.evidence, ['a', 'b', 'c']);
      expect(d.result!.visual.confidence, 1.0);
      expect(d.result!.visual.healthStatus, 'unhealthy');
      expect(d.result!.environmentNote, 'context only');
    });

    test('processing diagnoses are not done', () {
      expect(Diagnosis.fromJson({'id': 'x', 'status': 'processing'}).isDone, isFalse);
    });
  });

  group('rover and admin models', () {
    test('control is null when the rover is out of reach', () {
      final s = RoverStatus.fromJson({
        'online': false,
        'device_id': 'rover-01',
        'control': null,
        'session': null,
      });
      expect(s.control, isNull);
      expect(s.hasDevice, isTrue);
      expect(s.sessionOpen, isFalse);
    });

    test('proxied control availability is parsed without holding any secret key', () {
      final s = RoverStatus.fromJson({
        'online': true,
        'device_id': 'rover-01',
        'control': {'available': true, 'via': 'backend'},
        'session': {'open': true},
        'distance_cm': 44.0,
        'obstacle': true,
        'driving': false,
        'switches': {
          'mq5': {'desired': true, 'reported': true, 'warming_until': '2099-01-01T00:00:00Z'},
        },
      });
      expect(s.control!.available, isTrue);
      expect(s.control!.via, 'backend');
      expect(s.sessionOpen, isTrue);
      expect(s.distanceCm, 44.0);
      expect(s.obstacle, isTrue);
      expect(s.switches['mq5']!.desired, isTrue);
      expect(s.switches['mq5']!.warmingSeconds(), greaterThan(0));
    });

    test('missing or unavailable control block is treated as no control', () {
      expect(ControlInfo.tryParse({'available': false}), isNull);
      expect(ControlInfo.tryParse({'url': 'http://x:82', 'key': 'secret'}), isNull);
      expect(ControlInfo.tryParse('nope'), isNull);
    });

    test('new device carries both keys', () {
      final d = NewDevice.fromJson({
        'device_id': 'rover-01',
        'device_key': 'dk',
        'control_key': 'ck',
      });
      expect(d.deviceKey, 'dk');
      expect(d.controlKey, 'ck');
    });

    test('home tiles are capped at 5 and need a value', () {
      final h = HomeData.fromJson({
        'tiles': [
          for (var i = 0; i < 7; i++) {'sensor': 's$i', 'value': i.toDouble()},
          {'sensor': 'novalue'},
        ],
        'note': {'key': 'soil_dry', 'params': {'value': 22}},
      });
      expect(h.tiles, hasLength(5));
      expect(h.note!.key, 'soil_dry');
    });
  });

  group('admin SMS intent', () {
    test('builds an sms: uri with the number and an encoded body', () {
      final uri = buildSmsUri(
        '+91 98765-43210',
        'GAIA: Your verification code is 123456. Valid for 10 minutes. Do not share it.',
      );
      expect(uri.scheme, 'sms');
      expect(uri.path, '+919876543210');
      expect(uri.queryParameters['body'],
          'GAIA: Your verification code is 123456. Valid for 10 minutes. Do not share it.');
      expect(uri.toString(), startsWith('sms:+919876543210?body=GAIA%3A'));
    });
  });

  group('validators', () {
    test('phone numbers normalise to E.164', () {
      expect(normalizePhone('98765 43210'), '+919876543210');
      expect(normalizePhone('+91 98765 43210'), '+919876543210');
      expect(normalizePhone('919876543210'), '+919876543210');
      expect(isValidPhone('9876543210'), isTrue);
      expect(isValidPhone('12345'), isFalse);
    });

    test('usernames start with a letter', () {
      expect(isValidUsername('ravi_p'), isTrue);
      expect(isValidUsername('1ravi'), isFalse);
      expect(isValidUsername('_ravi'), isFalse);
      expect(isValidUsername('ab'), isFalse);
      expect(looksLikePhone('+91 98765 43210'), isTrue);
      expect(looksLikePhone('9876543210'), isTrue);
      expect(looksLikePhone('ravi_p'), isFalse);
    });

    test('passwords need 8 characters', () {
      expect(isValidPassword('1234567'), isFalse);
      expect(isValidPassword('12345678'), isTrue);
    });
  });

  group('SSE', () {
    test('events split across arbitrary chunks are reassembled', () {
      final p = SseParser();
      expect(p.add('event: stage\ndata: {"name":"plan'), isEmpty);
      final out = p.add('ning","label":"x"}\n\nevent: final\ndata: {"status":"ok"}\n\n');
      expect(out.map((e) => e.event), ['stage', 'final']);
      expect(jsonDecode(out.first.data)['name'], 'planning');
    });

    test('comments, CRLF and multi-line data are handled', () {
      final p = SseParser();
      final out = p.add(': keepalive\r\n\r\nevent: x\r\ndata: a\r\ndata: b\r\n\r\n');
      expect(out, hasLength(1));
      expect(out.single.data, 'a\nb');
    });

    test('parseChatEvent maps session, stage, final and error frames', () {
      expect(
        parseChatEvent(const SseEvent('session', '{"session_id":"s1"}')),
        isA<ChatSessionEvent>().having((e) => e.sessionId, 'sessionId', 's1'),
      );
      expect(
        parseChatEvent(const SseEvent('stage', '{"name":"querying","label":"…"}')),
        isA<ChatStageEvent>().having((e) => e.name, 'name', 'querying'),
      );
      final fin = parseChatEvent(const SseEvent(
        'final',
        '{"response":{"status":"ok","display":{"headline":"H"}},"session_id":"s9","message_id":"m3"}',
      ));
      expect(fin, isA<ChatFinalEvent>());
      final r = (fin as ChatFinalEvent).response;
      expect(r.display.headline, 'H');
      expect(r.sessionId, 's9');
      expect(r.messageId, 'm3');
      // A bare response (no wrapper) works too.
      final bare = parseChatEvent(const SseEvent('final', '{"status":"ok","answer_text":"hi"}'));
      expect((bare as ChatFinalEvent).response.answerText, 'hi');
      expect(
        parseChatEvent(const SseEvent('error', '{"reason":"text_llm_unavailable"}')),
        isA<ChatErrorEvent>().having((e) => e.reason, 'reason', 'text_llm_unavailable'),
      );
      expect(parseChatEvent(const SseEvent('final', 'not json')), isNull);
      expect(parseChatEvent(const SseEvent('mystery', '{}')), isNull);
    });
  });
}
