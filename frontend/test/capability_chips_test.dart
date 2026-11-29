import 'package:flutter_test/flutter_test.dart';
import 'package:gaia_farm/features/home/home_page.dart';

/// Integration regression: the system-status chips must understand the document the BACKEND really returns
/// (`/api/v1/capabilities` nests the agent service's report under `agents.capabilities`). Before this test the
/// chips read the top level and were always empty.
void main() {
  final agentDoc = {
    'status': 'ready',
    'llm': {
      'primary': {'name': 'llamacpp', 'model': 'Qwen3-VL-4B-Instruct-Q4_K_M', 'available': true},
      'fallback': {'name': 'gemini', 'configured': true, 'available': false},
    },
    'vision': {'available': true},
    'farm_db': {'connected': true},
    'embeddings': {'configured': true, 'available': true},
    'web_search': {'available': true, 'provider': 'ddgs'},
    'translation': {'available': false, 'provider': null},
    'weather': true,
    'nearby_shops': true,
  };

  test('reads the nested backend document', () {
    final chips = capabilityChips({
      'status': 'ready',
      'backend': {
        'database': true,
        'embeddings': {'configured': true, 'available': true, 'model': 'embeddinggemma-300m', 'dim': 768},
        'scheduler': {'running': true},
      },
      'agents': {'reachable': true, 'capabilities': agentDoc},
    });
    expect(chips['Agents'], isTrue);
    expect(chips['Backend DB'], isTrue);
    expect(chips['Embeddings'], isTrue);
    expect(chips['Qwen'], isTrue);
    expect(chips['Gemini'], isFalse);
    expect(chips['Database'], isTrue);
    expect(chips['Web'], isTrue);
    expect(chips['Translate'], isFalse);
    expect(chips['Weather'], isTrue);
    expect(chips['Shops'], isTrue);
  });

  test('agents unreachable shows red Agents chip and the backend chips only', () {
    final chips = capabilityChips({
      'status': 'degraded',
      'backend': {'database': true, 'embeddings': {'configured': false, 'available': false}},
      'agents': {'reachable': false, 'error': 'agents_unreachable'},
    });
    expect(chips['Agents'], isFalse);
    expect(chips['Backend DB'], isTrue);
    expect(chips['Embeddings'], isFalse);
    expect(chips.containsKey('Qwen'), isFalse);
  });

  test('a flat agent document is still accepted', () {
    final chips = capabilityChips(agentDoc);
    expect(chips['Qwen'], isTrue);
    expect(chips['Database'], isTrue);
    expect(chips.containsKey('Agents'), isFalse);
  });

  test('an empty document gives no chips', () {
    expect(capabilityChips(<String, dynamic>{}), isEmpty);
  });
}
