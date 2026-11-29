import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/l10n_ext.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/details_sheet.dart';
import '../../core/widgets/display_view.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../models/chat.dart';
import '../../state/chat_controller.dart';

class AskPage extends StatefulWidget {
  const AskPage({super.key});

  @override
  State<AskPage> createState() => _AskPageState();
}

class _AskPageState extends State<AskPage> {
  final _input = TextEditingController();
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    context.read<ChatController>().loadSessions();
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _send([String? text]) {
    final value = (text ?? _input.text).trim();
    if (value.isEmpty) return;
    final c = context.read<ChatController>();
    if (c.sending) return;
    _input.clear();
    c.send(value);
    _toBottom();
  }

  void _toBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      final bottom = _scroll.position.maxScrollExtent;
      // Only animate when there is somewhere to go: a driven scroll animation makes the
      // list ignore taps while it runs, even if the target equals the current position.
      if (bottom - _scroll.offset > 1) {
        _scroll.animateTo(bottom, duration: GaiaMotion.standard, curve: Curves.easeOut);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<ChatController>();
    return Scaffold(
      backgroundColor: Colors.transparent,
      endDrawer: const _SessionsDrawer(),
      body: Builder(
        builder: (context) => Column(
          children: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: GaiaSpacing.sm),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  IconButton(
                    tooltip: l10n.newChat,
                    onPressed: c.messages.isEmpty ? null : c.newChat,
                    icon: const Icon(Icons.add_comment_outlined),
                  ),
                  IconButton(
                    tooltip: l10n.chatHistory,
                    onPressed: () => Scaffold.of(context).openEndDrawer(),
                    icon: const Icon(Icons.history_rounded),
                  ),
                ],
              ),
            ),
            Expanded(
              child: c.messages.isEmpty
                  ? _EmptyAsk(onPick: _send)
                  : ListView.builder(
                      controller: _scroll,
                      padding: const EdgeInsets.fromLTRB(
                        GaiaSpacing.md,
                        0,
                        GaiaSpacing.md,
                        GaiaSpacing.md,
                      ),
                      itemCount: c.messages.length,
                      itemBuilder: (context, i) => Padding(
                        padding: const EdgeInsets.only(bottom: GaiaSpacing.md),
                        child: _MessageView(message: c.messages[i], onFollowUp: _send),
                      ),
                    ),
            ),
            _InputBar(controller: _input, sending: c.sending, onSend: _send),
          ],
        ),
      ),
    );
  }
}

class _EmptyAsk extends StatelessWidget {
  const _EmptyAsk({required this.onPick});
  final ValueChanged<String> onPick;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(GaiaSpacing.lg),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            StateView(
              icon: Icons.auto_awesome_rounded,
              title: l10n.askEmptyTitle,
              message: l10n.askEmptyBody,
            ),
            const SizedBox(height: GaiaSpacing.sm),
            for (final s in [l10n.suggestion1, l10n.suggestion2, l10n.suggestion3])
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: ActionChip(
                  avatar: Icon(Icons.north_east_rounded, size: 16, color: context.scheme.primary),
                  label: Text(s),
                  onPressed: () => onPick(s),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _InputBar extends StatelessWidget {
  const _InputBar({required this.controller, required this.sending, required this.onSend});

  final TextEditingController controller;
  final bool sending;
  final VoidCallback onSend;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
          GaiaSpacing.md,
          GaiaSpacing.xs,
          GaiaSpacing.md,
          GaiaSpacing.sm,
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            Expanded(
              child: TextField(
                key: const Key('ask_input'),
                controller: controller,
                minLines: 1,
                maxLines: 4,
                textInputAction: TextInputAction.send,
                onSubmitted: (_) => onSend(),
                decoration: InputDecoration(
                  hintText: l10n.askHint,
                  contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(GaiaRadius.pill),
                    borderSide: BorderSide(color: context.palette.line),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(GaiaRadius.pill),
                    borderSide: BorderSide(color: context.palette.line),
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            SizedBox(
              width: 52,
              height: 52,
              child: IconButton.filled(
                key: const Key('ask_send'),
                tooltip: l10n.send,
                onPressed: sending ? null : onSend,
                icon: sending
                    ? const SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2.2),
                      )
                    : const Icon(Icons.arrow_upward_rounded),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _MessageView extends StatelessWidget {
  const _MessageView({required this.message, required this.onFollowUp});

  final ChatMessage message;
  final ValueChanged<String> onFollowUp;

  @override
  Widget build(BuildContext context) {
    if (message.isUser) {
      return Align(
        alignment: AlignmentDirectional.centerEnd,
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.82),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            decoration: BoxDecoration(
              color: context.scheme.primary,
              borderRadius: BorderRadius.circular(20).copyWith(
                bottomRight: const Radius.circular(6),
              ),
            ),
            child: Text(
              message.text,
              style: context.text.bodyLarge?.copyWith(color: context.scheme.onPrimary),
            ),
          ),
        ),
      );
    }
    return GaiaCard(child: _AssistantBody(message: message, onFollowUp: onFollowUp));
  }
}

class _AssistantBody extends StatelessWidget {
  const _AssistantBody({required this.message, required this.onFollowUp});

  final ChatMessage message;
  final ValueChanged<String> onFollowUp;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    if (message.pending) {
      return Row(
        children: [
          const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2.2),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: AnimatedSwitcher(
              duration: GaiaMotion.quick,
              child: Text(
                l10n.stageLabel(message.stage),
                key: ValueKey(message.stage),
                style: context.text.bodyMedium?.copyWith(color: context.palette.muted),
              ),
            ),
          ),
        ],
      );
    }
    if (message.error != null) {
      final text = message.error == 'network'
          ? l10n.errorNetwork
          : message.error == 'unavailable'
              ? l10n.askUnavailable
              : l10n.errorGeneric;
      return Row(
        children: [
          Icon(Icons.error_outline_rounded, color: context.palette.bad),
          const SizedBox(width: 10),
          Expanded(child: Text(text)),
          TextButton(
            onPressed: context.read<ChatController>().retryLast,
            child: Text(l10n.retry),
          ),
        ],
      );
    }
    final r = message.response;
    if (r == null) return Text(message.text);

    void openDetails() => showDetailsSheet(
          context,
          sections: responseSections(
            context,
            answerText: r.answerText,
            details: r.details,
            observations: r.observations,
            sources: r.sources,
            raw: r.raw,
          ),
        );

    if (r.isUnavailable) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.cloud_off_rounded, color: context.palette.muted),
              const SizedBox(width: 10),
              Expanded(child: Text(l10n.askUnavailable)),
            ],
          ),
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: DetailsButton(onPressed: openDetails),
          ),
        ],
      );
    }
    if (r.display.isEmpty) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(r.answerText.isEmpty ? message.text : r.answerText),
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: DetailsButton(onPressed: openDetails),
          ),
        ],
      );
    }
    return DisplayView(
      display: r.display,
      banner: r.isPartial ? l10n.askPartial : null,
      onDetails: openDetails,
      onFollowUp: onFollowUp,
    );
  }
}

class _SessionsDrawer extends StatelessWidget {
  const _SessionsDrawer();

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<ChatController>();
    return Drawer(
      child: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.all(GaiaSpacing.md),
              child: Text(l10n.chatHistory, style: context.text.titleLarge),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: GaiaSpacing.md),
              child: OutlinedButton.icon(
                onPressed: () {
                  c.newChat();
                  Navigator.of(context).pop();
                },
                icon: const Icon(Icons.add_rounded),
                label: Text(l10n.newChat),
              ),
            ),
            const SizedBox(height: GaiaSpacing.sm),
            Expanded(
              child: c.sessions.isEmpty
                  ? StateView(icon: Icons.forum_outlined, title: l10n.noChats)
                  : ListView(
                      children: [
                        for (final s in c.sessions)
                          ListTile(
                            selected: s.id == c.sessionId,
                            leading: const Icon(Icons.chat_bubble_outline_rounded),
                            title: Text(s.title, maxLines: 2, overflow: TextOverflow.ellipsis),
                            onTap: () {
                              c.openSession(s.id);
                              Navigator.of(context).pop();
                            },
                          ),
                      ],
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
