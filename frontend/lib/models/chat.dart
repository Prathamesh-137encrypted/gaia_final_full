import 'display.dart';
import 'json_utils.dart';

class ChatSessionInfo {
  const ChatSessionInfo({required this.id, required this.title, this.updatedAt});
  final String id;
  final String title;
  final DateTime? updatedAt;

  factory ChatSessionInfo.fromJson(Map<String, dynamic> j) => ChatSessionInfo(
        id: asString(j['id']),
        title: asString(j['title'], '…'),
        updatedAt: asDate(j['updated_at']),
      );
}

/// One bubble in the Ask tab. Assistant bubbles carry the agent response (display block).
class ChatMessage {
  ChatMessage({
    required this.role,
    this.text = '',
    this.response,
    this.stage,
    this.pending = false,
    this.error,
  });
  final String role; // user | assistant
  String text;
  AgentResponse? response;

  /// Last streamed stage name (translating|planning|querying|searching|writing).
  String? stage;
  bool pending;

  /// Machine key: 'network' | 'unavailable' | 'generic'.
  String? error;

  bool get isUser => role == 'user';

  /// Rebuild from `GET /chat/sessions/{id}` messages.
  factory ChatMessage.fromJson(Map<String, dynamic> j) {
    final role = asString(j['role'], 'assistant');
    if (role == 'user') {
      return ChatMessage(role: 'user', text: asString(j['content']));
    }
    final display = j['display'];
    final meta = asMap(j['meta']);
    final merged = <String, dynamic>{
      ...meta,
      if (display != null) 'display': display,
      'answer_text': asString(j['content']),
    };
    return ChatMessage(
      role: 'assistant',
      text: asString(j['content']),
      response: AgentResponse.fromJson(merged),
    );
  }
}

/// Events relayed by `POST /chat/stream`.
sealed class ChatEvent {
  const ChatEvent();
}

class ChatSessionEvent extends ChatEvent {
  const ChatSessionEvent(this.sessionId);
  final String sessionId;
}

class ChatStageEvent extends ChatEvent {
  const ChatStageEvent(this.name, this.label);
  final String name;
  final String label;
}

class ChatFinalEvent extends ChatEvent {
  const ChatFinalEvent(this.response);
  final AgentResponse response;
}

class ChatErrorEvent extends ChatEvent {
  const ChatErrorEvent(this.reason);
  final String reason;
}
