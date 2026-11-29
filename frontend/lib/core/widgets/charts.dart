import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';

import '../../l10n/app_localizations.dart';
import '../../models/display.dart';
import '../format.dart';
import '../l10n_ext.dart';
import '../theme/app_theme.dart';
import 'gaia_widgets.dart';

/// Tiny trend line for sensor tiles.
class Sparkline extends StatelessWidget {
  const Sparkline({super.key, required this.values, required this.color, this.height = 34});

  final List<double> values;
  final Color color;
  final double height;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: height,
      width: double.infinity,
      child: CustomPaint(painter: _SparkPainter(values, color)),
    );
  }
}

class _SparkPainter extends CustomPainter {
  _SparkPainter(this.values, this.color);
  final List<double> values;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    if (values.length < 2) return;
    final lo = values.reduce(math.min);
    final hi = values.reduce(math.max);
    final span = (hi - lo).abs() < 1e-9 ? 1.0 : hi - lo;
    Offset at(int i) => Offset(
          size.width * i / (values.length - 1),
          size.height - 3 - (size.height - 6) * ((values[i] - lo) / span),
        );
    final path = Path()..moveTo(at(0).dx, at(0).dy);
    for (var i = 1; i < values.length; i++) {
      final a = at(i - 1);
      final b = at(i);
      final mid = (a.dx + b.dx) / 2;
      path.cubicTo(mid, a.dy, mid, b.dy, b.dx, b.dy);
    }
    final fill = Path.from(path)
      ..lineTo(size.width, size.height)
      ..lineTo(0, size.height)
      ..close();
    canvas.drawPath(
      fill,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [color.withValues(alpha: 0.28), color.withValues(alpha: 0)],
        ).createShader(Offset.zero & size),
    );
    canvas.drawPath(
      path,
      Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.2
        ..strokeCap = StrokeCap.round,
    );
  }

  @override
  bool shouldRepaint(_SparkPainter old) => old.values != values || old.color != color;
}

String _axisTime(DateTime t, Duration span, String locale) {
  if (span.inHours >= 36) return formatDay(t, locale);
  final hh = t.hour.toString().padLeft(2, '0');
  final mm = t.minute.toString().padLeft(2, '0');
  return '$hh:$mm';
}

/// Line chart with an optional min/max band, drawn from a chart spec's points.
class LineSpecChart extends StatelessWidget {
  const LineSpecChart({
    super.key,
    required this.points,
    this.unit,
    this.color,
    this.height = 150,
    this.decimals = 1,
  });

  final List<ChartPoint> points;
  final String? unit;
  final Color? color;
  final double height;
  final int decimals;

  @override
  Widget build(BuildContext context) {
    if (points.isEmpty) return SizedBox(height: height);
    final c = color ?? context.scheme.primary;
    final p = context.palette;
    final locale = Localizations.localeOf(context).languageCode;
    final t0 = points.first.t.millisecondsSinceEpoch.toDouble();
    double x(ChartPoint pt) => (pt.t.millisecondsSinceEpoch - t0) / 60000.0; // minutes
    final spots = [for (final pt in points) FlSpot(x(pt), pt.v)];
    final hasBand = points.any((pt) => pt.min != null && pt.max != null);
    final minSpots = [for (final pt in points) FlSpot(x(pt), pt.min ?? pt.v)];
    final maxSpots = [for (final pt in points) FlSpot(x(pt), pt.max ?? pt.v)];

    final all = [
      ...spots.map((s) => s.y),
      if (hasBand) ...minSpots.map((s) => s.y),
      if (hasBand) ...maxSpots.map((s) => s.y),
    ];
    var lo = all.reduce(math.min);
    var hi = all.reduce(math.max);
    final pad = (hi - lo).abs() < 1e-9 ? math.max(1.0, hi.abs() * 0.1) : (hi - lo) * 0.18;
    lo -= pad;
    hi += pad;
    final maxX = spots.last.x <= 0 ? 1.0 : spots.last.x;
    final span = points.last.t.difference(points.first.t);

    LineChartBarData bar(List<FlSpot> s, {bool main = false}) => LineChartBarData(
          spots: s,
          isCurved: s.length > 2,
          curveSmoothness: 0.22,
          preventCurveOverShooting: true,
          color: main ? c : Colors.transparent,
          barWidth: main ? 3 : 0,
          isStrokeCapRound: true,
          dotData: FlDotData(show: main && s.length <= 2),
          belowBarData: BarAreaData(
            show: main && !hasBand,
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: [c.withValues(alpha: 0.22), c.withValues(alpha: 0)],
            ),
          ),
        );

    return SizedBox(
      height: height,
      child: LineChart(
        LineChartData(
          minX: 0,
          maxX: maxX,
          minY: lo,
          maxY: hi,
          gridData: FlGridData(
            drawVerticalLine: false,
            horizontalInterval: (hi - lo) / 3,
            getDrawingHorizontalLine: (_) => FlLine(color: p.line, strokeWidth: 1),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles: const AxisTitles(),
            rightTitles: const AxisTitles(),
            leftTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 38,
                interval: (hi - lo) / 3,
                getTitlesWidget: (v, meta) {
                  if (v == meta.min || v == meta.max) return const SizedBox.shrink();
                  return Text(
                    formatNumber(v, decimals: hi - lo < 6 ? 1 : 0),
                    style: context.text.labelSmall?.copyWith(color: p.muted),
                  );
                },
              ),
            ),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                interval: maxX / 3,
                getTitlesWidget: (v, meta) {
                  if (v == meta.max && maxX > 1) return const SizedBox.shrink();
                  final t = points.first.t.add(Duration(minutes: v.round()));
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(
                      _axisTime(t, span, locale),
                      style: context.text.labelSmall?.copyWith(color: p.muted),
                    ),
                  );
                },
              ),
            ),
          ),
          lineTouchData: LineTouchData(
            touchTooltipData: LineTouchTooltipData(
              getTooltipItems: (touched) => [
                for (final s in touched)
                  if (s.barIndex == (hasBand ? 2 : 0))
                    LineTooltipItem(
                      formatValue(s.y, unit, decimals: decimals),
                      const TextStyle(color: Colors.white, fontWeight: FontWeight.w700),
                    )
                  else
                    null,
              ],
            ),
          ),
          lineBarsData: [
            if (hasBand) bar(minSpots),
            if (hasBand) bar(maxSpots),
            bar(spots, main: true),
          ],
          betweenBarsData: [
            if (hasBand)
              BetweenBarsData(
                fromIndex: 0,
                toIndex: 1,
                color: c.withValues(alpha: 0.16),
              ),
          ],
        ),
      ),
    );
  }
}

class BarSpecChart extends StatelessWidget {
  const BarSpecChart({super.key, required this.points, this.unit, this.color, this.height = 150});

  final List<ChartPoint> points;
  final String? unit;
  final Color? color;
  final double height;

  @override
  Widget build(BuildContext context) {
    if (points.isEmpty) return SizedBox(height: height);
    final c = color ?? context.scheme.primary;
    final p = context.palette;
    final locale = Localizations.localeOf(context).languageCode;
    final span = points.last.t.difference(points.first.t);
    final maxV = points.map((e) => e.v).reduce(math.max);
    final step = math.max(1, (points.length / 4).ceil());
    return SizedBox(
      height: height,
      child: BarChart(
        BarChartData(
          maxY: maxV <= 0 ? 1 : maxV * 1.2,
          alignment: BarChartAlignment.spaceAround,
          gridData: FlGridData(
            drawVerticalLine: false,
            getDrawingHorizontalLine: (_) => FlLine(color: p.line, strokeWidth: 1),
          ),
          borderData: FlBorderData(show: false),
          titlesData: FlTitlesData(
            topTitles: const AxisTitles(),
            rightTitles: const AxisTitles(),
            leftTitles: const AxisTitles(),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 24,
                getTitlesWidget: (v, meta) {
                  final i = v.toInt();
                  if (i < 0 || i >= points.length || i % step != 0) {
                    return const SizedBox.shrink();
                  }
                  return Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(
                      _axisTime(points[i].t, span, locale),
                      style: context.text.labelSmall?.copyWith(color: p.muted),
                    ),
                  );
                },
              ),
            ),
          ),
          barTouchData: BarTouchData(
            touchTooltipData: BarTouchTooltipData(
              getTooltipItem: (group, gi, rod, ri) => BarTooltipItem(
                formatValue(rod.toY, unit, decimals: 1),
                const TextStyle(color: Colors.white, fontWeight: FontWeight.w700),
              ),
            ),
          ),
          barGroups: [
            for (var i = 0; i < points.length; i++)
              BarChartGroupData(
                x: i,
                barRods: [
                  BarChartRodData(
                    toY: points[i].v,
                    width: math.max(6, math.min(18, 220 / points.length)),
                    color: c,
                    borderRadius: const BorderRadius.vertical(top: Radius.circular(6)),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

/// Colour-coded timeline of sensor coverage statuses plus a legend.
class CoverageStrip extends StatelessWidget {
  const CoverageStrip({super.key, required this.segments, this.showLegend = true});

  final List<CoverageSegment> segments;
  final bool showLegend;

  @override
  Widget build(BuildContext context) {
    if (segments.isEmpty) return const SizedBox.shrink();
    final p = context.palette;
    final l10n = AppL10n.of(context);
    final colors = GaiaPaletteLike(
      recorded: p.coverageRecorded,
      off: p.coverageOff,
      noReading: p.coverageNoReading,
      offline: p.coverageOffline,
      unknown: p.coverageUnknown,
    );
    final used = {for (final s in segments) s.status};
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: SizedBox(
            height: 16,
            width: double.infinity,
            child: CustomPaint(painter: CoveragePainter(segments, colors)),
          ),
        ),
        if (showLegend) ...[
          const SizedBox(height: GaiaSpacing.sm),
          Wrap(
            spacing: 14,
            runSpacing: 6,
            children: [
              for (final s in CoverageStatus.values.where(used.contains))
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Container(
                      width: 10,
                      height: 10,
                      decoration: BoxDecoration(
                        color: coverageColor(colors, s),
                        shape: BoxShape.circle,
                      ),
                    ),
                    const SizedBox(width: 5),
                    Text(
                      l10n.coverageLabel(s),
                      style: context.text.labelSmall?.copyWith(color: p.muted),
                    ),
                  ],
                ),
            ],
          ),
        ],
      ],
    );
  }
}

class CoveragePainter extends CustomPainter {
  CoveragePainter(this.segments, this.colors);
  final List<CoverageSegment> segments;
  final GaiaPaletteLike colors;

  @override
  void paint(Canvas canvas, Size size) {
    if (segments.isEmpty) return;
    final start = segments.map((s) => s.start.millisecondsSinceEpoch).reduce(math.min);
    final end = segments.map((s) => s.end.millisecondsSinceEpoch).reduce(math.max);
    final span = math.max(1, end - start);
    for (final s in segments) {
      final l = size.width * (s.start.millisecondsSinceEpoch - start) / span;
      final r = size.width * (s.end.millisecondsSinceEpoch - start) / span;
      canvas.drawRect(
        Rect.fromLTRB(l, 0, math.max(r, l + 1), size.height),
        Paint()..color = coverageColor(colors, s.status),
      );
    }
  }

  @override
  bool shouldRepaint(CoveragePainter old) => old.segments != segments;
}

/// Half-circle gauge for a single value with an optional range and band label.
class GaugeChart extends StatelessWidget {
  const GaugeChart({
    super.key,
    required this.value,
    this.unit,
    this.min = 0,
    this.max = 100,
    this.bandLabel,
    this.color,
    this.decimals = 0,
  });

  final double value;
  final String? unit;
  final double min;
  final double max;
  final String? bandLabel;
  final Color? color;
  final int decimals;

  @override
  Widget build(BuildContext context) {
    final c = color ?? context.scheme.primary;
    final span = max - min <= 0 ? 1.0 : max - min;
    final fraction = ((value - min) / span).clamp(0.0, 1.0);
    return SizedBox(
      height: 130,
      width: double.infinity,
      child: CustomPaint(
        painter: _GaugePainter(fraction, c, context.palette.line),
        child: Align(
          alignment: const Alignment(0, 0.55),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                formatValue(value, unit, decimals: decimals),
                style: context.text.headlineSmall?.copyWith(fontWeight: FontWeight.w800),
              ),
              if (bandLabel != null)
                Text(
                  bandLabel!,
                  style: context.text.labelMedium?.copyWith(color: context.palette.muted),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _GaugePainter extends CustomPainter {
  _GaugePainter(this.fraction, this.color, this.track);
  final double fraction;
  final Color color;
  final Color track;

  @override
  void paint(Canvas canvas, Size size) {
    final radius = math.min(size.width / 2, size.height) - 10;
    final center = Offset(size.width / 2, size.height - 6);
    final rect = Rect.fromCircle(center: center, radius: radius);
    final base = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 16
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect, math.pi, math.pi, false, base..color = track);
    canvas.drawArc(rect, math.pi, math.pi * fraction, false, base..color = color);
  }

  @override
  bool shouldRepaint(_GaugePainter old) =>
      old.fraction != fraction || old.color != color || old.track != track;
}

/// Renders one agent chart spec as a titled card.
class SpecChart extends StatelessWidget {
  const SpecChart({super.key, required this.spec, this.height = 150});

  final ChartSpec spec;
  final double height;

  @override
  Widget build(BuildContext context) {
    final visual = sensorVisual(spec.sensor ?? '');
    final decimals = spec.sensor == null ? 1 : sensorDecimals(spec.sensor!);
    final Widget body = switch (spec.type) {
      ChartType.line => LineSpecChart(
          points: spec.points,
          unit: spec.unit,
          color: spec.sensor == null ? null : visual.color,
          height: height,
          decimals: decimals,
        ),
      ChartType.bar => BarSpecChart(
          points: spec.points,
          unit: spec.unit,
          color: spec.sensor == null ? null : visual.color,
          height: height,
        ),
      ChartType.coverage => CoverageStrip(segments: spec.segments),
      ChartType.gauge => GaugeChart(
          value: spec.value ?? 0,
          unit: spec.unit,
          min: spec.rangeMin ?? 0,
          max: spec.rangeMax ?? 100,
          bandLabel: spec.bandLabel,
          color: spec.sensor == null ? null : visual.color,
          decimals: decimals,
        ),
    };
    return GaiaCard(
      padding: const EdgeInsets.fromLTRB(
        GaiaSpacing.md,
        GaiaSpacing.md,
        GaiaSpacing.md,
        GaiaSpacing.sm,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (spec.title.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
              child: Row(
                children: [
                  if (spec.sensor != null) ...[
                    Icon(visual.icon, size: 18, color: visual.color),
                    const SizedBox(width: 6),
                  ],
                  Expanded(
                    child: Text(
                      spec.title,
                      style: context.text.titleSmall,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ],
              ),
            ),
          body,
        ],
      ),
    );
  }
}
