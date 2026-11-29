import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../l10n/app_localizations.dart';
import '../../models/display.dart';
import '../format.dart';
import '../l10n_ext.dart';
import '../theme/app_theme.dart';

/// One collapsible block inside the Details sheet.
class DetailSection {
  const DetailSection({required this.title, required this.child, this.initiallyOpen = false});
  final String title;
  final Widget child;
  final bool initiallyOpen;
}

/// The one place verbose data lives: tool trace, numbers, sources, model, raw JSON.
Future<void> showDetailsSheet(
  BuildContext context, {
  required List<DetailSection> sections,
  String? title,
}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (ctx) => DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.7,
      minChildSize: 0.4,
      maxChildSize: 0.95,
      builder: (ctx, controller) => DetailsSheetBody(
        title: title ?? AppL10n.of(ctx).details,
        sections: sections,
        controller: controller,
      ),
    ),
  );
}

class DetailsSheetBody extends StatelessWidget {
  const DetailsSheetBody({
    super.key,
    required this.title,
    required this.sections,
    this.controller,
  });

  final String title;
  final List<DetailSection> sections;
  final ScrollController? controller;

  @override
  Widget build(BuildContext context) {
    return ListView(
      controller: controller,
      padding: const EdgeInsets.fromLTRB(
        GaiaSpacing.md,
        0,
        GaiaSpacing.md,
        GaiaSpacing.xl,
      ),
      children: [
        Padding(
          padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
          child: Text(title, style: context.text.titleLarge),
        ),
        for (final s in sections)
          Theme(
            data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
            child: ExpansionTile(
              tilePadding: EdgeInsets.zero,
              childrenPadding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
              initiallyExpanded: s.initiallyOpen,
              title: Text(s.title, style: context.text.titleSmall),
              expandedCrossAxisAlignment: CrossAxisAlignment.start,
              expandedAlignment: Alignment.centerLeft,
              children: [s.child],
            ),
          ),
      ],
    );
  }
}

/// "Details" text button used under cards.
class DetailsButton extends StatelessWidget {
  const DetailsButton({super.key, required this.onPressed});
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return TextButton.icon(
      onPressed: onPressed,
      icon: const Icon(Icons.unfold_more_rounded, size: 18),
      label: Text(AppL10n.of(context).details),
    );
  }
}

class DetailRow extends StatelessWidget {
  const DetailRow(this.label, this.value, {super.key});
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 110,
            child: Text(label, style: context.text.bodySmall?.copyWith(color: context.palette.muted)),
          ),
          Expanded(child: SelectableText(value, style: context.text.bodyMedium)),
        ],
      ),
    );
  }
}

/// Pretty-printed JSON with a copy button (kept inside Details only).
class RawJsonView extends StatelessWidget {
  const RawJsonView({super.key, required this.data});
  final Object? data;

  @override
  Widget build(BuildContext context) {
    final text = const JsonEncoder.withIndent('  ').convert(data);
    final l10n = AppL10n.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: context.scheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(14),
          ),
          child: SelectableText(
            text,
            style: const TextStyle(fontFamily: 'monospace', fontSize: 11.5, height: 1.35),
          ),
        ),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            onPressed: () async {
              await Clipboard.setData(ClipboardData(text: text));
              if (context.mounted) {
                ScaffoldMessenger.of(context)
                    .showSnackBar(SnackBar(content: Text(l10n.copied)));
              }
            },
            icon: const Icon(Icons.copy_rounded, size: 16),
            label: Text(l10n.copy),
          ),
        ),
      ],
    );
  }
}

/// A secret (device key, control key) that stays masked until revealed, with a copy button.
class SecretRow extends StatefulWidget {
  const SecretRow({super.key, required this.label, required this.value});
  final String label;
  final String value;

  @override
  State<SecretRow> createState() => _SecretRowState();
}

class _SecretRowState extends State<SecretRow> {
  bool _shown = false;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(widget.label,
                    style: context.text.labelMedium?.copyWith(color: context.palette.muted)),
                SelectableText(
                  _shown ? widget.value : '•' * 16,
                  style: const TextStyle(fontFamily: 'monospace', fontSize: 14),
                ),
              ],
            ),
          ),
          IconButton(
            tooltip: l10n.details,
            onPressed: () => setState(() => _shown = !_shown),
            icon: Icon(_shown ? Icons.visibility_off_rounded : Icons.visibility_rounded),
          ),
          IconButton(
            tooltip: l10n.copy,
            onPressed: () async {
              await Clipboard.setData(ClipboardData(text: widget.value));
              if (context.mounted) {
                ScaffoldMessenger.of(context)
                    .showSnackBar(SnackBar(content: Text(l10n.copied)));
              }
            },
            icon: const Icon(Icons.copy_rounded),
          ),
        ],
      ),
    );
  }
}

/// Builds the standard sections for an agent response (chat answer or diagnosis).
List<DetailSection> responseSections(
  BuildContext context, {
  String answerText = '',
  required ResponseDetails details,
  List<Observation> observations = const [],
  List<SourceRef> sources = const [],
  Map<String, dynamic>? raw,
}) {
  final l10n = AppL10n.of(context);
  final locale = Localizations.localeOf(context).languageCode;
  final sections = <DetailSection>[];

  if (answerText.trim().isNotEmpty) {
    sections.add(DetailSection(
      title: l10n.detailsAnswer,
      initiallyOpen: true,
      child: SelectableText(answerText, style: context.text.bodyMedium),
    ));
  }
  if (observations.isNotEmpty) {
    sections.add(DetailSection(
      title: l10n.detailsObservations,
      child: Column(
        children: [
          for (final o in observations)
            DetailRow(
              '${l10n.sensorName(o.sensor)} · ${o.stat}',
              [
                if (o.value != null)
                  formatValue(o.value!, o.unit, decimals: sensorDecimals(o.sensor) + 1),
                if (o.count != null) 'n=${o.count}',
                if (o.basis != null) o.basis!,
                if (o.start != null && o.end != null)
                  '${formatTime(o.start!, locale)} → ${formatTime(o.end!, locale)}',
              ].join(' · '),
            ),
        ],
      ),
    ));
  }
  if (details.trace.isNotEmpty) {
    sections.add(DetailSection(
      title: l10n.detailsTools,
      child: Column(
        children: [
          for (final s in details.trace)
            DetailRow(
              s.tool,
              [
                s.status,
                if (s.ms != null) '${s.ms} ms',
                if (s.summary != null) s.summary!,
              ].join(' · '),
            ),
        ],
      ),
    ));
  }
  if (sources.isNotEmpty) {
    sections.add(DetailSection(
      title: l10n.detailsSources,
      child: Column(
        children: [
          for (final s in sources)
            ListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: Text(s.title.isEmpty ? (s.domain ?? s.id) : s.title,
                  maxLines: 2, overflow: TextOverflow.ellipsis),
              subtitle: Text([
                if (s.domain != null) s.domain!,
                if (s.asOf != null) s.asOf!,
                s.kind,
              ].join(' · ')),
              trailing: s.url == null ? null : const Icon(Icons.open_in_new_rounded, size: 18),
              onTap: s.url == null
                  ? null
                  : () => launchUrl(Uri.parse(s.url!), mode: LaunchMode.externalApplication),
            ),
        ],
      ),
    ));
  }
  final provider = [
    if (details.providerName != null) details.providerName!,
    if (details.providerModel != null) details.providerModel!,
    if (details.fallbackUsed) '(fallback${details.fallbackReason != null ? ': ${details.fallbackReason}' : ''})',
  ].join(' ');
  if (provider.isNotEmpty || details.plannerGroups.isNotEmpty || details.latencyMs != null) {
    sections.add(DetailSection(
      title: l10n.detailsProvider,
      child: Column(
        children: [
          if (provider.isNotEmpty) DetailRow(l10n.detailsProvider, provider),
          if (details.plannerGroups.isNotEmpty)
            DetailRow(l10n.detailsPlanner, details.plannerGroups.join(', ')),
          if (details.latencyMs != null)
            DetailRow(l10n.detailsLatency, '${(details.latencyMs! / 1000).toStringAsFixed(1)} s'),
        ],
      ),
    ));
  }
  if (details.translation.isNotEmpty) {
    sections.add(DetailSection(
      title: l10n.detailsTranslation,
      child: Column(
        children: [
          for (final e in details.translation.entries) DetailRow(e.key, '${e.value}'),
          if (details.englishMessage != null) DetailRow('EN ←', details.englishMessage!),
          if (details.englishAnswer != null) DetailRow('EN →', details.englishAnswer!),
        ],
      ),
    ));
  }
  if (details.warnings.isNotEmpty) {
    sections.add(DetailSection(
      title: l10n.detailsWarnings,
      child: Column(children: [for (final w in details.warnings) DetailRow('•', w)]),
    ));
  }
  if (raw != null && raw.isNotEmpty) {
    sections.add(DetailSection(title: l10n.detailsRaw, child: RawJsonView(data: raw)));
  }
  return sections;
}
