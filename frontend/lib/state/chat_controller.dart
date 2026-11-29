import 'dart:async';

import 'package:flutter/foundation.dart';

import '../models/chat.dart';
import '../services/api_exceptions.dart';
import '../services/gaia_api.dart';

/// Ask tab: one conversation at a time, answers streamed as stage updates then a final block.
class ChatController extends ChangeNotifier {
  ChatController({required this.api});

  final GaiaApi api;

  final List<ChatMessage> messages = [];
  List<ChatSessionInfo> sessions = [];
  String? sessionId;
  bool sending = false;

  StreamSubscription<ChatEvent>? _sub;
  bool _disposed = false;

  ChatMessage? get _pending =>
      messages.isNotEmpty && messages.last.pending ? messages.last : null;

  Future<void> send(String text) async {
    final message = text.trim();
    if (message.isEmpty || sending) return;
    sending = true;
    messages.add(ChatMessage(role: 'user', text: message));
    final reply = ChatMessage(role: 'assistant', pending: true, stage: 'planning');
    messages.add(reply);
    _notify();

    final done = Completer<void>();
    _sub = api.chatStream(sessionId: sessionId, message: message).listen(
      (event) {
        switch (event) {
          case ChatSessionEvent(:final sessionId):
            this.sessionId = sessionId;
          case ChatStageEvent(:final name):
            reply.stage = name;
          case ChatFinalEvent(:final response):
            reply
              ..response = response
              ..text = response.answerText
              ..pending = false
              ..stage = null;
            sessionId = response.sessionId ?? sessionId;
          case ChatErrorEvent():
            reply
              ..pending = false
              ..error = 'unavailable';
        }
        _notify();
      },
      onError: (Object e) {
        reply
          ..pending = false
          ..error = e is ApiException && e.isNetwork ? 'network' : 'generic';
        _notify();
        if (!done.isCompleted) done.complete();
      },
      onDone: () {
        if (reply.pending) {
          // Stream ended without a final frame.
          reply
            ..pending = false
            ..error = 'generic';
        }
        _notify();
        if (!done.isCompleted) done.complete();
      },
      cancelOnError: true,
    );
    await done.future;
    sending = false;
    _notify();
    unawaited(loadSessions());
  }

  Future<void> loadSessions() async {
    try {
      sessions = await api.chatSessions();
      _notify();
    } on ApiException {
      // The drawer simply shows what it had.
    }
  }

  Future<void> openSession(String id) async {
    await _sub?.cancel();
    sending = false;
    try {
      final loaded = await api.chatMessages(id);
      messages
        ..clear()
        ..addAll(loaded);
      sessionId = id;
      _notify();
    } on ApiException {
      // Keep the current conversation if the old one can't load.
    }
  }

  void newChat() {
    _sub?.cancel();
    sending = false;
    messages.clear();
    sessionId = null;
    _notify();
  }

  /// Re-sends the last user message after a failure.
  Future<void> retryLast() async {
    final lastUser = messages.lastWhere((m) => m.isUser, orElse: () => ChatMessage(role: 'user'));
    if (lastUser.text.isEmpty) return;
    if (_pending == null && messages.isNotEmpty && messages.last.error != null) {
      messages.removeLast(); // failed reply
      messages.removeLast(); // its question (send() re-adds it)
    }
    await send(lastUser.text);
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _sub?.cancel();
    super.dispose();
  }
}
