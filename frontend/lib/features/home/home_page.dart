import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/format.dart';
import '../../core/l10n_ext.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/charts.dart';
import '../../core/widgets/details_sheet.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../models/farm_data.dart';
import '../../services/api_exceptions.dart';
import '../../services/gaia_api.dart';
import '../../state/home_controller.dart';
import '../../state/session_controller.dart';

class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.onNavigate});

  /// Switches the shell tab (1 = Ask, 2 = Diagnose, 3 = Rover).
  final ValueChanged<int> onNavigate;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  late final HomeController _home;

  @override
  void initState() {
    super.initState();
    // Captured once: `context` must not be used in dispose.
    _home = context.read<HomeController>();
    _home.start();
  }

  @override
  void dispose() {
    // The controller outlives the page (shell-owned); only the timer stops.
    _home.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<HomeController>();
    final farm = context.watch<SessionController>().farm;
    final data = c.data;

    Widget body;
    if (c.loading && data == null) {
      body = const _HomeSkeleton();
    } else if (data == null) {
      body = ListView(children: [
        SizedBox(
          height: 360,
          child: StateView(
            icon: c.error == 'network' ? Icons.wifi_off_rounded : Icons.error_outline_rounded,
            title: c.error == 'network' ? l10n.errorNetwork : l10n.errorGeneric,
            onRetry: c.load,
          ),
        ),
      ]);
    } else {
      body = _HomeContent(data: data, farmName: farm.name, onNavigate: widget.onNavigate);
    }
    return RefreshIndicator(onRefresh: () => c.load(silent: true), child: body);
  }
}

class _HomeSkeleton extends StatelessWidget {
  const _HomeSkeleton();

  @override
  Widget build(BuildContext context) {
    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(GaiaSpacing.md),
      children: const [
        Skeleton(height: 30, width: 200),
        SizedBox(height: GaiaSpacing.md),
        Skeleton(height: 70, radius: 22),
        SizedBox(height: GaiaSpacing.md),
        Row(
          children: [
            Expanded(child: Skeleton(height: 130, radius: 22)),
            SizedBox(width: GaiaSpacing.sm),
            Expanded(child: Skeleton(height: 130, radius: 22)),
          ],
        ),
        SizedBox(height: GaiaSpacing.sm),
        Row(
          children: [
            Expanded(child: Skeleton(height: 130, radius: 22)),
            SizedBox(width: GaiaSpacing.sm),
            Expanded(child: Skeleton(height: 130, radius: 22)),
          ],
        ),
      ],
    );
  }
}

class _HomeContent extends StatelessWidget {
  const _HomeContent({required this.data, required this.farmName, required this.onNavigate});

  final HomeData data;
  final String farmName;
  final ValueChanged<int> onNavigate;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final locale = Localizations.localeOf(context).languageCode;
    final p = context.palette;
    final note = l10n.noteText(data.note);
    final rover = data.rover;

    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(
        GaiaSpacing.md,
        GaiaSpacing.xs,
        GaiaSpacing.md,
        GaiaSpacing.xl,
      ),
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                farmName.isEmpty ? l10n.appName : farmName,
                style: context.text.headlineSmall,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            Pill(
              label: rover.online ? l10n.roverOnline : l10n.roverOffline,
              color: rover.online ? p.ok : p.muted,
              icon: rover.online ? Icons.wifi_rounded : Icons.wifi_off_rounded,
            ),
          ],
        ),
        if (rover.lastSeen != null)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              l10n.lastSeen(formatTime(rover.lastSeen!, locale)),
              style: context.text.bodySmall?.copyWith(color: p.muted),
            ),
          ),
        const SizedBox(height: GaiaSpacing.md),
        if (note != null) ...[
          GaiaCard(
            color: context.scheme.primary.withValues(alpha: 0.08),
            child: Row(
              children: [
                Icon(Icons.wb_sunny_rounded, color: p.amber),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(l10n.today,
                          style: context.text.labelMedium?.copyWith(color: p.muted)),
                      const SizedBox(height: 2),
                      Text(note, style: context.text.bodyLarge),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: GaiaSpacing.md),
        ],
        if (data.tiles.isEmpty)
          GaiaCard(
            child: StateView(
              icon: Icons.sensors_off_rounded,
              title: l10n.noSensorData,
              message: l10n.noSensorDataHint,
            ),
          )
        else
          LayoutBuilder(
            builder: (context, box) {
              final w = (box.maxWidth - GaiaSpacing.sm) / 2;
              return Wrap(
                spacing: GaiaSpacing.sm,
                runSpacing: GaiaSpacing.sm,
                children: [
                  for (final t in data.tiles)
                    SizedBox(
                      width: data.tiles.length.isOdd && t == data.tiles.last
                          ? box.maxWidth
                          : w,
                      child: SensorTileCard(tile: t),
                    ),
                ],
              );
            },
          ),
        const SizedBox(height: GaiaSpacing.lg),
        Row(
          children: [
            Expanded(
              child: _QuickAction(
                icon: Icons.chat_bubble_rounded,
                label: l10n.quickAsk,
                onTap: () => onNavigate(1),
              ),
            ),
            const SizedBox(width: GaiaSpacing.sm),
            Expanded(
              child: _QuickAction(
                icon: Icons.document_scanner_rounded,
                label: l10n.quickDiagnose,
                onTap: () => onNavigate(2),
              ),
            ),
            const SizedBox(width: GaiaSpacing.sm),
            Expanded(
              child: _QuickAction(
                icon: Icons.edit_note_rounded,
                label: l10n.quickNote,
                onTap: () => showNoteSheet(context),
              ),
            ),
          ],
        ),
        Align(
          alignment: AlignmentDirectional.centerEnd,
          child: DetailsButton(onPressed: () => showSystemStatus(context)),
        ),
      ],
    );
  }
}

class _QuickAction extends StatelessWidget {
  const _QuickAction({required this.icon, required this.label, required this.onTap});

  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return GaiaCard(
      onTap: onTap,
      padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 8),
      child: Column(
        children: [
          Icon(icon, color: context.scheme.primary, size: 28),
          const SizedBox(height: 8),
          Text(
            label,
            textAlign: TextAlign.center,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: context.text.labelMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
        ],
      ),
    );
  }
}

/// One sensor: big value, band chip, tiny trend. Tap for the day/week chart.
class SensorTileCard extends StatelessWidget {
  const SensorTileCard({super.key, required this.tile});

  final SensorTile tile;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final visual = sensorVisual(tile.sensor);
    final band = tile.band;
    return GaiaCard(
      onTap: () => showSensorSheet(context, tile),
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(7),
                decoration: BoxDecoration(
                  color: visual.color.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(11),
                ),
                child: Icon(visual.icon, size: 18, color: visual.color),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  l10n.sensorName(tile.sensor),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: context.text.labelLarge?.copyWith(color: p.muted),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(
            formatValue(tile.value ?? 0, tile.unit, decimals: sensorDecimals(tile.sensor)),
            style: context.text.headlineMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          if (band != null && band.key.isNotEmpty)
            Pill(label: l10n.bandName(band.key), color: p.tone(band.tone)),
          const SizedBox(height: 8),
          Sparkline(values: tile.trend.map((e) => e.v).toList(), color: visual.color),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------- sheets

Future<void> showSensorSheet(BuildContext context, SensorTile tile) {
  final api = context.read<GaiaApi>();
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (_) => _SensorSheet(api: api, tile: tile),
  );
}

class _SensorSheet extends StatefulWidget {
  const _SensorSheet({required this.api, required this.tile});
  final GaiaApi api;
  final SensorTile tile;

  @override
  State<_SensorSheet> createState() => _SensorSheetState();
}

class _SensorSheetState extends State<_SensorSheet> {
  static const _ranges = {'24h': 'last_hours:24', '7d': 'last_days:7'};
  String _range = '24h';
  SensorSeries? _series;
  bool _loading = true;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _failed = false;
    });
    try {
      final s = await widget.api.series(widget.tile.sensor, _ranges[_range]!);
      if (mounted) setState(() => _series = s);
    } on ApiException {
      if (mounted) setState(() => _failed = true);
    }
    if (mounted) setState(() => _loading = false);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final visual = sensorVisual(widget.tile.sensor);
    final s = _series;
    final decimals = sensorDecimals(widget.tile.sensor);
    final unit = s?.unit ?? widget.tile.unit;
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        GaiaSpacing.md,
        0,
        GaiaSpacing.md,
        GaiaSpacing.xl,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(visual.icon, color: visual.color),
              const SizedBox(width: 8),
              Expanded(
                child: Text(l10n.sensorName(widget.tile.sensor), style: context.text.titleLarge),
              ),
              SegmentedButton<String>(
                showSelectedIcon: false,
                segments: [
                  for (final k in _ranges.keys) ButtonSegment(value: k, label: Text(k)),
                ],
                selected: {_range},
                onSelectionChanged: (v) {
                  setState(() => _range = v.first);
                  _load();
                },
              ),
            ],
          ),
          const SizedBox(height: GaiaSpacing.md),
          if (_loading)
            const Skeleton(height: 170, radius: 18)
          else if (_failed)
            StateView(icon: Icons.error_outline_rounded, title: l10n.errorGeneric, onRetry: _load)
          else if (s == null || s.points.isEmpty)
            StateView(icon: Icons.show_chart_rounded, title: l10n.noSensorData)
          else ...[
            LineSpecChart(points: s.points, unit: unit, color: visual.color, decimals: decimals),
            const SizedBox(height: GaiaSpacing.md),
            Row(
              children: [
                if (s.stats.min != null)
                  Expanded(child: _Stat('min', s.stats.min!, unit, decimals)),
                if (s.stats.mean != null)
                  Expanded(child: _Stat('⌀', s.stats.mean!, unit, decimals)),
                if (s.stats.max != null)
                  Expanded(child: _Stat('max', s.stats.max!, unit, decimals)),
              ],
            ),
            if (s.coverage.isNotEmpty) ...[
              const SizedBox(height: GaiaSpacing.md),
              CoverageStrip(segments: s.coverage),
            ],
          ],
        ],
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat(this.label, this.value, this.unit, this.decimals);
  final String label;
  final double value;
  final String? unit;
  final int decimals;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(label, style: context.text.labelSmall?.copyWith(color: context.palette.muted)),
        Text(
          formatValue(value, unit, decimals: decimals),
          style: context.text.titleMedium,
        ),
      ],
    );
  }
}

Future<void> showNoteSheet(BuildContext context) {
  final controller = TextEditingController();
  final home = context.read<HomeController>();
  final l10n = AppL10n.of(context);
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (ctx) => Padding(
      padding: EdgeInsets.fromLTRB(
        GaiaSpacing.lg,
        0,
        GaiaSpacing.lg,
        GaiaSpacing.lg + MediaQuery.of(ctx).viewInsets.bottom,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(l10n.quickNote, style: Theme.of(ctx).textTheme.titleLarge),
          const SizedBox(height: GaiaSpacing.md),
          TextField(
            controller: controller,
            autofocus: true,
            minLines: 3,
            maxLines: 5,
            decoration: InputDecoration(hintText: l10n.noteHint),
          ),
          const SizedBox(height: GaiaSpacing.md),
          FilledButton(
            onPressed: () async {
              final text = controller.text.trim();
              if (text.isEmpty) return;
              final navigator = Navigator.of(ctx);
              final messenger = ScaffoldMessenger.of(ctx);
              try {
                await home.addNote(text);
                navigator.pop();
                messenger.showSnackBar(SnackBar(content: Text(l10n.noteSaved)));
              } on ApiException catch (e) {
                messenger.showSnackBar(SnackBar(
                  content: Text(e.isNetwork ? l10n.errorNetwork : l10n.errorGeneric),
                ));
              }
            },
            child: Text(l10n.save),
          ),
        ],
      ),
    ),
  );
}

/// Capability chips (green/red) with the raw readiness JSON behind the usual Details pattern.
Future<void> showSystemStatus(BuildContext context) async {
  final api = context.read<GaiaApi>();
  final l10n = AppL10n.of(context);
  Map<String, dynamic> caps = {};
  var failed = false;
  try {
    caps = await api.capabilities();
  } on ApiException {
    failed = true;
  }
  if (!context.mounted) return;
  final chips = capabilityChips(caps);
  await showDetailsSheet(
    context,
    title: l10n.systemStatus,
    sections: [
      DetailSection(
        title: l10n.systemStatus,
        initiallyOpen: true,
        child: failed
            ? Text(l10n.errorNetwork)
            : Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final e in chips.entries)
                    Pill(
                      label: e.key,
                      color: e.value ? context.palette.ok : context.palette.bad,
                      icon: e.value ? Icons.check_rounded : Icons.close_rounded,
                    ),
                ],
              ),
      ),
      if (caps.isNotEmpty) DetailSection(title: l10n.detailsRaw, child: RawJsonView(data: caps)),
    ],
  );
}

/// Flattens the readiness document into name -> up/down for display.
///
/// The backend returns `{status, backend: {database, embeddings, scheduler}, agents: {reachable, capabilities: {...}}}`
/// where `agents.capabilities` is the agent service's own document. A flat agent document is still accepted.
Map<String, bool> capabilityChips(Map<String, dynamic> raw) {
  final out = <String, bool>{};
  bool? flag(Object? v) {
    if (v is bool) return v;
    if (v is Map) {
      if (v['available'] is bool) return v['available'] as bool;
      if (v['connected'] is bool) return v['connected'] as bool;
    }
    return null;
  }

  var caps = raw;
  final agents = raw['agents'];
  if (agents is Map) {
    if (agents['reachable'] is bool) out['Agents'] = agents['reachable'] as bool;
    final inner = agents['capabilities'];
    caps = inner is Map ? Map<String, dynamic>.from(inner) : <String, dynamic>{};
  }
  final backend = raw['backend'];
  if (backend is Map) {
    if (backend['database'] is bool) out['Backend DB'] = backend['database'] as bool;
    final emb = flag(backend['embeddings']);
    if (emb != null) out['Embeddings'] = emb;
  }

  final llm = caps['llm'];
  if (llm is Map && llm['primary'] is Map) {
    out['Qwen'] = flag(llm['primary']) ?? false;
    if (llm['fallback'] is Map && (llm['fallback'] as Map)['configured'] == true) {
      out['Gemini'] = flag(llm['fallback']) ?? false;
    }
  }
  const names = {
    'vision': 'Vision',
    'farm_db': 'Database',
    'embeddings': 'Search',
    'web_search': 'Web',
    'translation': 'Translate',
    'weather': 'Weather',
    'nearby_shops': 'Shops',
  };
  names.forEach((k, label) {
    final v = flag(caps[k]);
    if (v != null) out[label] = v;
  });
  return out;
}
