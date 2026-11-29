import 'package:flutter/material.dart';

import '../../l10n/app_localizations.dart';
import '../../models/display.dart';
import '../l10n_ext.dart';
import '../theme/app_theme.dart';
import 'charts.dart';
import 'details_sheet.dart';
import 'gaia_widgets.dart';

/// Renders an agent `display` block: headline, at most 3 notes, at most 2 charts,
/// badges, one short advice, follow-up chips and a Details button. Nothing else.
class DisplayView extends StatelessWidget {
  const DisplayView({
    super.key,
    required this.display,
    this.banner,
    this.onDetails,
    this.onFollowUp,
  });

  final DisplayBlock display;

  /// Optional one-line notice (e.g. "numbers shown, explanation unavailable").
  final String? banner;
  final VoidCallback? onDetails;
  final ValueChanged<String>? onFollowUp;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final l10n = AppL10n.of(context);
    final notes = display.notes.take(DisplayBlock.maxNotes).toList();
    final charts = display.charts.take(DisplayBlock.maxCharts).toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (display.headline.isNotEmpty)
          Text(display.headline, style: context.text.titleLarge?.copyWith(height: 1.25)),
        if (banner != null) ...[
          const SizedBox(height: GaiaSpacing.sm),
          Row(
            children: [
              Icon(Icons.info_outline_rounded, size: 18, color: p.warn),
              const SizedBox(width: 8),
              Expanded(
                child: Text(banner!, style: context.text.bodySmall?.copyWith(color: p.warn)),
              ),
            ],
          ),
        ],
        if (notes.isNotEmpty) ...[
          const SizedBox(height: GaiaSpacing.sm),
          for (final n in notes)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Padding(
                    padding: const EdgeInsets.only(top: 7, right: 10),
                    child: Container(
                      width: 7,
                      height: 7,
                      decoration: BoxDecoration(
                        color: context.scheme.primary,
                        shape: BoxShape.circle,
                      ),
                    ),
                  ),
                  Expanded(child: Text(n, style: context.text.bodyLarge)),
                ],
              ),
            ),
        ],
        for (final c in charts)
          Padding(
            padding: const EdgeInsets.only(top: GaiaSpacing.md),
            child: SpecChart(spec: c, height: 130),
          ),
        if (display.advice != null) ...[
          const SizedBox(height: GaiaSpacing.md),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(GaiaSpacing.md),
            decoration: BoxDecoration(
              color: p.amber.withValues(alpha: 0.13),
              borderRadius: BorderRadius.circular(GaiaRadius.control),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.lightbulb_rounded, size: 20, color: p.amber),
                const SizedBox(width: 10),
                Expanded(child: Text(display.advice!, style: context.text.bodyMedium)),
              ],
            ),
          ),
        ],
        if (display.badges.isNotEmpty) ...[
          const SizedBox(height: GaiaSpacing.md),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final b in display.badges)
                Pill(label: l10n.badgeLabel(b), color: _badgeColor(context, b)),
            ],
          ),
        ],
        if (display.followUps.isNotEmpty && onFollowUp != null) ...[
          const SizedBox(height: GaiaSpacing.sm),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final f in display.followUps.take(DisplayBlock.maxFollowUps))
                ActionChip(label: Text(f), onPressed: () => onFollowUp!(f)),
            ],
          ),
        ],
        if (onDetails != null)
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: DetailsButton(onPressed: onDetails!),
          ),
      ],
    );
  }

  Color _badgeColor(BuildContext context, String badge) {
    final p = context.palette;
    return switch (badge) {
      'farm_data' || 'knowledge' => p.ok,
      'web' || 'policy' => p.info,
      'weather' || 'shops' => const Color(0xFF7E57C2),
      'partial' || 'cloud_fallback' => p.warn,
      _ => p.muted,
    };
  }
}
