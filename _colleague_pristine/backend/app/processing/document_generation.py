"""Deterministic Layer 1 (window), Layer 2 (daily), and optional Layer 3 (LLM digest) generators."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.domain.sensors import get_sensor_definition
from app.domain.timeutil import day_part, day_part_order, fmt_local
from app.infrastructure.database.models import SensorWindow
from app.infrastructure.providers.llm import ChatTurn, TextGenerationProvider
from app.knowledge.store import ChunkDraft


def _sensor_order(keys) -> list[str]:
    order = ["temperature", "humidity", "soil_moisture", "soil_moisture_adc", "mq2", "mq5", "mq6"]
    return sorted(keys, key=lambda k: (order.index(k) if k in order else 99, k))


def window_source_id(device_id: str, window_start: datetime, plot_id: str | None = None) -> str:
    base = f"{device_id}:{window_start.strftime('%Y-%m-%dT%H:%MZ')}"
    return f"{base}:{plot_id}" if plot_id else base


def daily_source_id(device_id: str, d: date, plot_id: str | None = None) -> str:
    base = f"{device_id}:{d.isoformat()}"
    return f"{base}:{plot_id}" if plot_id else base


def build_window_document(
    *,
    device_label: str,
    windows: list[SensorWindow],
    tz: ZoneInfo,
    reasons: dict[str, str] | None = None,
) -> ChunkDraft | None:
    """Layer 1: deterministic textual summary for one closed sensor window."""
    reasons = reasons or {}
    rag = [w for w in windows if get_sensor_definition(w.sensor_name).rag_relevant and w.count > 0 and w.avg_value is not None]
    if not rag:
        return None
    ws, we = rag[0].window_start, rag[0].window_end
    local_start = ws.astimezone(tz)
    part = day_part(local_start)
    header = (
        f"Field sensor readings from {device_label} on {local_start:%A %d %B %Y}, "
        f"{local_start:%H:%M}–{we.astimezone(tz):%H:%M} ({part}, farm time)."
    )
    lines, notable = [header], []
    by_sensor = {w.sensor_name: w for w in rag}
    for key in _sensor_order(by_sensor):
        w = by_sensor[key]
        spec = get_sensor_definition(key)
        assert w.avg_value is not None and w.min_value is not None and w.max_value is not None
        band = spec.band_for(w.avg_value)
        band_txt = f" — {band.label}: {band.note}" if band else ""
        lines.append(
            f"- {spec.label}: average {spec.with_unit(w.avg_value)} "
            f"(min {spec.with_unit(w.min_value)}, max {spec.with_unit(w.max_value)}, "
            f"{w.count} reading{'s' if w.count != 1 else ''}){band_txt}."
        )
        if spec.bands:
            peak_band = spec.band_for(w.max_value)
            if peak_band and band and peak_band.label != band.label and peak_band is spec.bands[-1]:
                notable.append(
                    f"{spec.label.lower()} peaked in the '{peak_band.label}' band at {spec.with_unit(w.max_value)}"
                )
            low_band = spec.band_for(w.min_value)
            if low_band and band and low_band.label != band.label and low_band is spec.bands[0]:
                notable.append(
                    f"{spec.label.lower()} dipped into the '{low_band.label}' band at {spec.with_unit(w.min_value)}"
                )

    for key in _sensor_order(k for k in reasons if k not in by_sensor and get_sensor_definition(k).rag_relevant):
        lines.append(f"- {get_sensor_definition(key).label}: not recorded in this window - {reasons[key]}.")
    if notable:
        lines.append("Notable: " + "; ".join(notable) + ".")

    return ChunkDraft(
        title=f"Sensor window · {local_start:%a %d %b %Y %H:%M}–{we.astimezone(tz):%H:%M} · {device_label}",
        content="\n".join(lines),
        time_start=ws,
        time_end=we,
        meta={
            "kind": "window",
            "farm_id": rag[0].farm_id,
            "plot_id": rag[0].plot_id,
            "device_id": rag[0].device_id,
            "external_device_id": device_label,
            "date": local_start.date().isoformat(),
            "day_part": part,
            "sensors": sorted(by_sensor),
            "not_recorded": {k: v for k, v in reasons.items() if k not in by_sensor},
            "stats": {
                k: {
                    "avg": round(w.avg_value, 3),
                    "min": w.min_value,
                    "max": w.max_value,
                    "count": w.count,
                    "unit": w.unit,
                }
                for k, w in by_sensor.items()
                if w.avg_value is not None
            },
        },
    )


@dataclass
class _DailyAgg:
    count: int = 0
    total: float = 0.0
    min_value: float = float("inf")
    max_value: float = float("-inf")
    min_ts: datetime | None = None
    max_ts: datetime | None = None

    def add(self, w: SensorWindow) -> None:
        if w.count <= 0 or w.avg_value is None or w.min_value is None or w.max_value is None:
            return
        self.count += w.count
        self.total += w.avg_value * w.count
        if w.min_value < self.min_value:
            self.min_value, self.min_ts = w.min_value, w.min_ts
        if w.max_value > self.max_value:
            self.max_value, self.max_ts = w.max_value, w.max_ts

    @property
    def avg(self) -> float:
        return self.total / self.count if self.count else float("nan")


def _coverage_spans_text(windows: list[SensorWindow], tz: ZoneInfo) -> str:
    spans: list[list[datetime]] = []
    for ws, we in sorted({(w.window_start, w.window_end) for w in windows}):
        if spans and ws <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], we)
        else:
            spans.append([ws, we])
    parts = [f"{a.astimezone(tz):%H:%M}–{b.astimezone(tz):%H:%M}" for a, b in spans]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def build_daily_document(
    *,
    device_label: str,
    day: date,
    windows: list[SensorWindow],
    tz: ZoneInfo,
    switch_lines: list[str] | None = None,
) -> ChunkDraft | None:
    """Layer 2: deterministic daily summary covering averages, extremes, day parts, and coverage."""
    rag = [w for w in windows if get_sensor_definition(w.sensor_name).rag_relevant and w.count > 0 and w.avg_value is not None]
    if not rag:
        return None
    per_sensor: dict[str, _DailyAgg] = defaultdict(_DailyAgg)
    per_part: dict[tuple[str, str], _DailyAgg] = defaultdict(_DailyAgg)
    events: list[str] = []
    for w in sorted(rag, key=lambda item: item.window_start):
        per_sensor[w.sensor_name].add(w)
        per_part[(w.sensor_name, day_part(w.window_start.astimezone(tz)))].add(w)

    n_windows = len({w.window_start for w in rag})
    n_readings = sum(w.count for w in rag)
    lines = [
        f"Daily field summary for {day:%A %d %B %Y} from {device_label}. "
        f"Data covers {_coverage_spans_text(rag, tz)} farm time ({n_windows} windows, {n_readings} readings)."
    ]
    if switch_lines:
        lines.append("Sensor on/off during the day: " + " ".join(switch_lines))

    parts_order = day_part_order()
    for key in _sensor_order(per_sensor):
        spec, agg = get_sensor_definition(key), per_sensor[key]
        if agg.count == 0 or agg.min_ts is None or agg.max_ts is None:
            continue
        band = spec.band_for(agg.avg)
        lines.append(
            f"{spec.label}: daily average {spec.with_unit(agg.avg)}"
            + (f" ({band.label})" if band else "")
            + f"; lowest {spec.with_unit(agg.min_value)} at {fmt_local(agg.min_ts, tz, '%H:%M')}; "
            f"highest {spec.with_unit(agg.max_value)} at {fmt_local(agg.max_ts, tz, '%H:%M')}."
        )
        profile = [
            f"{p} {spec.with_unit(per_part[(key, p)].avg)}"
            for p in parts_order
            if (key, p) in per_part and per_part[(key, p)].count > 0
        ]
        if len(profile) > 1:
            lines.append(f"  By time of day: {', '.join(profile)}.")
        if spec.bands:
            hi_band, lo_band = spec.bands[-1], spec.bands[0]
            ordered = sorted(rag, key=lambda item: item.window_start)
            first_hi = next(
                (w for w in ordered if w.sensor_name == key and w.max_value is not None and hi_band.contains(w.max_value)),
                None,
            )
            first_lo = next(
                (w for w in ordered if w.sensor_name == key and w.min_value is not None and lo_band.contains(w.min_value)),
                None,
            )
            if first_hi:
                events.append(
                    f"{spec.label.lower()} reached '{hi_band.label}' from {fmt_local(first_hi.window_start, tz, '%H:%M')}"
                    + (f" ({hi_band.note})" if hi_band.note else "")
                )
            if first_lo and lo_band.label not in ("baseline",):
                events.append(
                    f"{spec.label.lower()} fell into '{lo_band.label}' from {fmt_local(first_lo.window_start, tz, '%H:%M')}"
                    + (f" ({lo_band.note})" if lo_band.note else "")
                )

    if events:
        lines.append("Threshold events: " + "; ".join(events) + ".")

    return ChunkDraft(
        title=f"Daily sensor summary · {day:%a %d %b %Y} · {device_label}",
        content="\n".join(lines),
        time_start=min(w.window_start for w in rag),
        time_end=max(w.window_end for w in rag),
        meta={
            "kind": "daily",
            "farm_id": rag[0].farm_id,
            "plot_id": rag[0].plot_id,
            "device_id": rag[0].device_id,
            "external_device_id": device_label,
            "date": day.isoformat(),
            "sensors": sorted(per_sensor),
            "switch_notes": switch_lines or [],
            "stats": {
                k: {"avg": round(a.avg, 3), "min": a.min_value, "max": a.max_value, "count": a.count}
                for k, a in per_sensor.items()
                if a.count > 0
            },
        },
    )


DIGEST_SYSTEM = """You are an agronomy assistant writing a short interpretation of one day of \
field sensor data for a farmer.
Rules:
- Use ONLY the facts in the provided summary. Do not introduce any new numbers, dates, or times.
- 3 to 5 sentences in plain language.
- Mention plausible agronomic implications as possibilities, not certainties.
- MQ gas values are uncalibrated relative ADC indices; never convert them to ppm."""


def build_llm_digest(
    *,
    llm: TextGenerationProvider,
    daily: ChunkDraft,
    farm_id: str,
    plot_id: str | None,
    device_id: str,
    device_label: str,
    day: date,
) -> ChunkDraft:
    """Layer 3: optional LLM interpretation explicitly tagged as non-measurement prose."""
    text = llm.complete(
        system=DIGEST_SYSTEM,
        turns=[ChatTurn("user", f"Daily summary:\n{daily.content}\n\nWrite the interpretation.")],
        temperature=0.3,
        max_tokens=500,
    )
    return ChunkDraft(
        title=f"AI interpretation of field conditions · {day:%a %d %b %Y} · {device_label}",
        content=f"AI-generated interpretation (not measurements) for {day:%A %d %B %Y}: {text}",
        time_start=daily.time_start,
        time_end=daily.time_end,
        meta={
            "kind": "digest",
            "is_interpretation": True,
            "is_measurement": False,
            "generated_by": "llm",
            "model": llm.model_id,
            "farm_id": farm_id,
            "plot_id": plot_id,
            "device_id": device_id,
            "external_device_id": device_label,
            "date": day.isoformat(),
            "rollup_hash": daily.content_hash,
        },
    )
