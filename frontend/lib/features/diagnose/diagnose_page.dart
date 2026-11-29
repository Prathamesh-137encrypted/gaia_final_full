import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../../core/format.dart';
import '../../core/l10n_ext.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/charts.dart';
import '../../core/widgets/details_sheet.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../models/diagnosis.dart';
import '../../state/diagnose_controller.dart';
import '../../state/rover_controller.dart';

typedef PickedImage = ({Uint8List bytes, String name});
typedef ImagePick = Future<PickedImage?> Function(ImageSource source);

Future<PickedImage?> pickImageFromDevice(ImageSource source) async {
  final file = await ImagePicker().pickImage(source: source, maxWidth: 1600, imageQuality: 88);
  if (file == null) return null;
  return (bytes: await file.readAsBytes(), name: file.name);
}

class DiagnosePage extends StatefulWidget {
  const DiagnosePage({super.key, this.pickImage = pickImageFromDevice});

  final ImagePick pickImage;

  @override
  State<DiagnosePage> createState() => _DiagnosePageState();
}

class _DiagnosePageState extends State<DiagnosePage> {
  final _crop = TextEditingController();
  bool _grabbingRover = false;

  @override
  void initState() {
    super.initState();
    final c = context.read<DiagnoseController>();
    _crop.text = c.cropHint;
    c.loadHistory();
  }

  @override
  void dispose() {
    _crop.dispose();
    super.dispose();
  }

  Future<void> _pick(ImageSource source) async {
    final c = context.read<DiagnoseController>();
    final picked = await widget.pickImage(source);
    if (picked != null) c.setImage(picked.bytes, picked.name);
  }

  Future<void> _fromRover() async {
    final rover = context.read<RoverController>();
    final diag = context.read<DiagnoseController>();
    final l10n = AppL10n.of(context);
    setState(() => _grabbingRover = true);
    await rover.capture();
    if (!mounted) return;
    setState(() => _grabbingRover = false);
    final id = rover.captureId;
    if (id != null && rover.captureBytes != null) {
      diag.useRoverCapture(id, rover.captureBytes);
    } else {
      showError(context, l10n.captureExpired);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<DiagnoseController>();
    return ListView(
      padding: const EdgeInsets.fromLTRB(
        GaiaSpacing.md,
        GaiaSpacing.xs,
        GaiaSpacing.md,
        GaiaSpacing.xl,
      ),
      children: [
        _ImageArea(bytes: c.imageBytes, hasRoverCapture: c.captureRequestId != null, onClear: c.reset),
        const SizedBox(height: GaiaSpacing.sm),
        Row(
          children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: c.submitting ? null : () => _pick(ImageSource.camera),
                icon: const Icon(Icons.photo_camera_rounded),
                label: Text(l10n.diagTakePhoto),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: c.submitting ? null : () => _pick(ImageSource.gallery),
                icon: const Icon(Icons.photo_library_rounded),
                label: Text(l10n.diagGallery),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: c.submitting || _grabbingRover ? null : _fromRover,
                icon: _grabbingRover
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.smart_toy_rounded),
                label: Text(l10n.diagFromRover, overflow: TextOverflow.ellipsis),
              ),
            ),
          ],
        ),
        const SizedBox(height: GaiaSpacing.md),
        TextField(
          key: const Key('crop_hint'),
          controller: _crop,
          onChanged: c.setCropHint,
          textCapitalization: TextCapitalization.words,
          decoration: InputDecoration(
            labelText: l10n.diagCropHint,
            prefixIcon: const Icon(Icons.spa_outlined),
          ),
        ),
        const SizedBox(height: GaiaSpacing.md),
        FilledButton.icon(
          key: const Key('analyze'),
          onPressed: c.hasImage && !c.submitting ? c.submit : null,
          icon: c.submitting
              ? const SizedBox(
                  width: 20,
                  height: 20,
                  child: CircularProgressIndicator(strokeWidth: 2.2),
                )
              : const Icon(Icons.biotech_rounded),
          label: Text(c.submitting ? l10n.diagAnalyzing : l10n.diagAnalyze),
        ),
        if (c.error != null) ...[
          const SizedBox(height: GaiaSpacing.md),
          GaiaCard(
            child: Row(
              children: [
                Icon(Icons.error_outline_rounded, color: context.palette.bad),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(c.error == 'network' ? l10n.errorNetwork : l10n.diagFailed),
                ),
              ],
            ),
          ),
        ],
        if (c.current != null) ...[
          const SizedBox(height: GaiaSpacing.md),
          DiagnosisCard(diagnosis: c.current!, image: c.imageBytes),
        ],
        if (c.history.isNotEmpty) ...[
          const SizedBox(height: GaiaSpacing.lg),
          Text(l10n.diagHistory, style: context.text.titleMedium),
          const SizedBox(height: GaiaSpacing.sm),
          for (final d in c.history)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: _HistoryTile(diagnosis: d, onTap: () => c.open(d)),
            ),
        ],
      ],
    );
  }
}

class _ImageArea extends StatelessWidget {
  const _ImageArea({required this.bytes, required this.hasRoverCapture, required this.onClear});

  final Uint8List? bytes;
  final bool hasRoverCapture;
  final VoidCallback onClear;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final hasImage = bytes != null || hasRoverCapture;
    return AspectRatio(
      aspectRatio: 4 / 3,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(GaiaRadius.card),
        child: Stack(
          fit: StackFit.expand,
          children: [
            Container(
              color: context.scheme.surfaceContainerHighest,
              child: bytes != null
                  ? Image.memory(bytes!, fit: BoxFit.cover, gaplessPlayback: true)
                  : Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Icon(
                          hasRoverCapture ? Icons.smart_toy_rounded : Icons.add_a_photo_rounded,
                          size: 46,
                          color: p.muted,
                        ),
                        const SizedBox(height: 8),
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 24),
                          child: Text(
                            l10n.diagNoImage,
                            textAlign: TextAlign.center,
                            style: context.text.bodyMedium?.copyWith(color: p.muted),
                          ),
                        ),
                      ],
                    ),
            ),
            if (hasImage)
              Positioned(
                top: 8,
                right: 8,
                child: IconButton.filledTonal(
                  onPressed: onClear,
                  icon: const Icon(Icons.close_rounded),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

Color _healthColor(BuildContext context, String status) {
  final p = context.palette;
  return switch (status) {
    'healthy' => p.ok,
    'unhealthy' => p.bad,
    _ => p.warn,
  };
}

/// Result card: plant, status chip, rough confidence, at most 3 evidence bullets, one context chart.
class DiagnosisCard extends StatelessWidget {
  const DiagnosisCard({super.key, required this.diagnosis, this.image});

  final Diagnosis diagnosis;
  final Uint8List? image;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;

    if (!diagnosis.isDone) {
      return const GaiaCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Skeleton(height: 22, width: 180),
            SizedBox(height: 12),
            Skeleton(height: 14),
            SizedBox(height: 8),
            Skeleton(height: 14, width: 220),
          ],
        ),
      );
    }
    final r = diagnosis.result;
    if (diagnosis.status == DiagnosisStatus.failed || r == null || r.status == 'error') {
      return GaiaCard(child: StateView(icon: Icons.sentiment_dissatisfied_rounded, title: l10n.diagFailed));
    }
    final v = r.visual;
    if (!v.isPlant) {
      return GaiaCard(child: StateView(icon: Icons.local_florist_outlined, title: l10n.diagNotPlant));
    }

    final title = r.display.headline.isNotEmpty ? r.display.headline : (v.plant ?? l10n.diagResult);
    final evidence = v.evidence.isNotEmpty ? v.evidence : r.display.notes;
    final conf = v.confidence;
    final hc = _healthColor(context, v.healthStatus);

    return GaiaCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (image != null)
                ClipRRect(
                  borderRadius: BorderRadius.circular(14),
                  child: Image.memory(image!, width: 64, height: 64, fit: BoxFit.cover),
                ),
              if (image != null) const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(title, style: context.text.titleLarge, maxLines: 3),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: [
                        Pill(label: l10n.healthLabel(v.healthStatus), color: hc, filled: true),
                        if (v.severity != 'unknown')
                          Pill(label: l10n.severityName(v.severity), color: p.warn),
                      ],
                    ),
                  ],
                ),
              ),
            ],
          ),
          if (conf != null) ...[
            const SizedBox(height: GaiaSpacing.md),
            Row(
              children: [
                Text(l10n.confidenceRough, style: context.text.labelMedium),
                const Spacer(),
                Text('${(conf * 100).round()}%', style: context.text.labelLarge),
              ],
            ),
            const SizedBox(height: 6),
            ClipRRect(
              borderRadius: BorderRadius.circular(8),
              child: LinearProgressIndicator(
                value: conf,
                minHeight: 10,
                color: hc,
                backgroundColor: p.line,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              l10n.confidenceCaveat,
              style: context.text.labelSmall?.copyWith(color: p.muted),
            ),
          ],
          if (evidence.isNotEmpty) ...[
            const SizedBox(height: GaiaSpacing.md),
            Text(l10n.diagEvidence, style: context.text.titleSmall),
            const SizedBox(height: 6),
            for (final e in evidence.take(VisualFinding.maxEvidence))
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
                        decoration: BoxDecoration(color: hc, shape: BoxShape.circle),
                      ),
                    ),
                    Expanded(child: Text(e)),
                  ],
                ),
              ),
          ],
          if (r.display.advice != null) ...[
            const SizedBox(height: GaiaSpacing.sm),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: p.amber.withValues(alpha: 0.13),
                borderRadius: BorderRadius.circular(GaiaRadius.control),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.lightbulb_rounded, size: 20, color: p.amber),
                  const SizedBox(width: 10),
                  Expanded(child: Text(r.display.advice!)),
                ],
              ),
            ),
          ],
          if (r.display.charts.isNotEmpty) ...[
            const SizedBox(height: GaiaSpacing.md),
            Text(l10n.diagEnvironment, style: context.text.titleSmall),
            const SizedBox(height: 6),
            SpecChart(spec: r.display.charts.first, height: 110),
            const SizedBox(height: 4),
            Text(
              l10n.diagContextNote,
              style: context.text.labelSmall?.copyWith(color: p.muted),
            ),
          ],
          const SizedBox(height: GaiaSpacing.sm),
          Text(
            l10n.diagDisclaimer,
            style: context.text.labelSmall?.copyWith(
              color: p.muted,
              fontStyle: FontStyle.italic,
            ),
          ),
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: DetailsButton(
              onPressed: () => showDetailsSheet(
                context,
                sections: responseSections(
                  context,
                  details: r.details,
                  observations: r.environmentObservations,
                  sources: r.sources,
                  raw: r.raw,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _HistoryTile extends StatelessWidget {
  const _HistoryTile({required this.diagnosis, required this.onTap});

  final Diagnosis diagnosis;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final locale = Localizations.localeOf(context).languageCode;
    final r = diagnosis.result;
    final status = r?.visual.healthStatus ?? 'uncertain';
    final name = r?.display.headline.isNotEmpty == true
        ? r!.display.headline
        : (r?.visual.plant ?? diagnosis.cropHint ?? l10n.diagResult);
    return GaiaCard(
      onTap: onTap,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      child: Row(
        children: [
          Icon(Icons.eco_rounded, color: _healthColor(context, status)),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(name, maxLines: 1, overflow: TextOverflow.ellipsis,
                    style: context.text.titleSmall),
                if (diagnosis.createdAt != null)
                  Text(
                    formatTime(diagnosis.createdAt!, locale),
                    style: context.text.labelSmall?.copyWith(color: context.palette.muted),
                  ),
              ],
            ),
          ),
          if (diagnosis.isDone && r != null)
            Pill(label: l10n.healthLabel(status), color: _healthColor(context, status)),
        ],
      ),
    );
  }
}
