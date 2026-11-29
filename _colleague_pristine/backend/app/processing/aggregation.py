"""Dirty-window sensor aggregation, partial-window query merging, and knowledge indexing."""

from __future__ import annotations

import logging
import statistics
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.sensors import get_sensor_definition, toggle_for_sensor
from app.domain.timeutil import ensure_utc, get_tz, local_date
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import Device, DirtyWindow, Farm, SensorReading, SensorWindow
from app.infrastructure.providers.llm import TextGenerationProvider
from app.knowledge.embeddings import EmbeddingProvider
from app.knowledge.store import KnowledgeStore
from app.processing.collection import CollectionTimeline, build_collection_timelines
from app.processing.coverage import (
    INVALID,
    OFF,
    RECORDED,
    CoverageService,
    CoverageTracker,
    window_missing_reasons,
)
from app.processing.daily_rollup import DailyRollupService
from app.processing.document_generation import build_window_document, window_source_id

log = logging.getLogger(__name__)


@dataclass
class AggregationReport:
    windows_aggregated: int = 0
    windows_indexed: int = 0
    open_windows: int = 0
    days_rolled_up: int = 0
    digests_written: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "windows_aggregated": self.windows_aggregated,
            "windows_indexed": self.windows_indexed,
            "open_windows": self.open_windows,
            "days_rolled_up": self.days_rolled_up,
            "digests_written": self.digests_written,
            "errors": self.errors,
        }


def aggregate_window(
    session: Session,
    *,
    farm_id: str,
    device_id: str,
    window_start: datetime,
    minutes: int,
) -> list[SensorWindow]:
    """Recompute deterministic statistics for all sensors in one window (idempotent).

    Groups by ``(plot_id, sensor_name)`` so mobile rovers moving between plots
    never mix readings across plot boundaries.
    """
    ws = ensure_utc(window_start)
    we = ws + timedelta(minutes=minutes)

    rows = session.execute(
        sa.select(
            SensorReading.plot_id,
            SensorReading.sensor_name,
            SensorReading.recorded_at,
            SensorReading.value,
            SensorReading.unit,
            SensorReading.quality_status,
        )
        .where(
            SensorReading.device_id == device_id,
            SensorReading.recorded_at >= ws,
            SensorReading.recorded_at < we,
        )
        .order_by(SensorReading.recorded_at.asc(), SensorReading.id.asc())
    ).all()

    session.execute(
        sa.delete(SensorWindow).where(
            SensorWindow.device_id == device_id,
            SensorWindow.window_start == ws,
        )
    )
    session.flush()

    timeline = CollectionTimeline(session, device_id, up_to=we)
    cov = CoverageTracker(session, device_id, ws, we, now=we)
    window_buckets = list(cov.buckets())

    grouped_ok: dict[tuple[str | None, str], list[tuple[datetime, float]]] = defaultdict(list)
    grouped_non_ok: dict[tuple[str | None, str], list[str]] = defaultdict(list)
    excluded_disabled: dict[tuple[str | None, str], int] = defaultdict(int)
    units: dict[tuple[str | None, str], str] = {}

    for plot_id, sensor_name, rec_at, val, unit, q_status in rows:
        key = (plot_id, sensor_name)
        rec_utc = ensure_utc(rec_at)
        enabled, _ = timeline.is_sensor_enabled_at(sensor_name, rec_utc)
        if not enabled:
            excluded_disabled[key] += 1
            continue
        units[key] = unit or get_sensor_definition(sensor_name).unit
        if q_status == "ok" and val is not None:
            grouped_ok[key].append((rec_utc, float(val)))
        else:
            grouped_non_ok[key].append(q_status or "unknown")

    all_keys = sorted(set(grouped_ok.keys()) | set(grouped_non_ok.keys()), key=lambda k: (k[0] or "", k[1]))
    windows: list[SensorWindow] = []

    for plot_id, sensor_name in all_keys:
        key = (plot_id, sensor_name)
        ok_pts = grouped_ok.get(key, [])
        non_ok = grouped_non_ok.get(key, [])
        plot_scope_key = plot_id or ""
        unit = units[key]

        toggle = toggle_for_sensor(sensor_name)
        timing = timeline.interval_breakdown(toggle, ws, we)
        b_statuses = [cov.sensor_status(sensor_name, b) for b in window_buckets]
        rec_b = sum(1 for st in b_statuses if st == RECORDED)
        off_b = sum(1 for st in b_statuses if st == OFF)
        inv_b = sum(1 for st in b_statuses if st == INVALID)
        active_b = len(b_statuses) - off_b
        completeness_pct = round((rec_b / active_b) * 100.0, 2) if active_b > 0 else None

        cov_meta = {
            "ok_count": len(ok_pts),
            "non_ok_count": len(non_ok),
            "non_ok_statuses": non_ok,
            "excluded_disabled_count": excluded_disabled.get(key, 0),
            "collection_enabled_minutes": timing["enabled_minutes"],
            "collection_disabled_minutes": timing["disabled_minutes"],
            "partial_collection": timing["had_enabled"] and timing["had_disabled"],
            "invalid_buckets": inv_b,
            "completeness_pct": completeness_pct,
        }

        if ok_pts:
            values = [v for _, v in ok_pts]
            min_idx = min(range(len(values)), key=values.__getitem__)
            max_idx = max(range(len(values)), key=values.__getitem__)
            q_status = "partial" if (non_ok or timing["had_disabled"]) else "ok"
            win = SensorWindow(
                farm_id=farm_id,
                plot_id=plot_id,
                plot_scope_key=plot_scope_key,
                device_id=device_id,
                sensor_name=sensor_name,
                unit=unit,
                window_start=ws,
                window_end=we,
                count=len(values),
                min_value=values[min_idx],
                max_value=values[max_idx],
                avg_value=statistics.fmean(values),
                std_value=statistics.pstdev(values) if len(values) > 1 else 0.0,
                first_value=values[0],
                last_value=values[-1],
                first_ts=ok_pts[0][0],
                last_ts=ok_pts[-1][0],
                min_ts=ok_pts[min_idx][0],
                max_ts=ok_pts[max_idx][0],
                quality_status=q_status,
                coverage_metadata=cov_meta,
            )
        else:
            # Never coalesce missing/offline/off readings to 0.0
            win = SensorWindow(
                farm_id=farm_id,
                plot_id=plot_id,
                plot_scope_key=plot_scope_key,
                device_id=device_id,
                sensor_name=sensor_name,
                unit=unit,
                window_start=ws,
                window_end=we,
                count=0,
                min_value=None,
                max_value=None,
                avg_value=None,
                std_value=None,
                first_value=None,
                last_value=None,
                first_ts=None,
                last_ts=None,
                min_ts=None,
                max_ts=None,
                quality_status=non_ok[0] if non_ok else "no_reading",
                coverage_metadata=cov_meta,
            )
        windows.append(win)

    session.add_all(windows)
    session.flush()
    return windows


class AggregationService:
    """Processes dirty windows, builds deterministic summaries, and handles partial-window queries."""

    _lock = threading.Lock()

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        embedder: EmbeddingProvider,
        llm: TextGenerationProvider,
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.embedder = embedder
        self.llm = llm
        self.settings = settings

    def process_dirty_windows(
        self,
        *,
        include_open: bool = False,
        now: datetime | None = None,
    ) -> AggregationReport:
        ref_now = ensure_utc(now or utcnow())
        minutes = self.settings.sensor_window_minutes
        cutoff = ref_now - timedelta(minutes=minutes, seconds=self.settings.ingest_grace_seconds)
        report = AggregationReport()

        with self._lock, self.session_factory() as s:
            dirty_rows = s.execute(
                sa.select(
                    DirtyWindow.device_id,
                    DirtyWindow.window_start,
                    DirtyWindow.farm_id,
                    DirtyWindow.marked_at,
                ).order_by(DirtyWindow.window_start.asc())
            ).all()

            days_to_rollup: set[tuple[str, date]] = set()
            devices_seen: set[str] = set()
            store = KnowledgeStore(s, self.embedder)

            for device_id, raw_ws, farm_id, marked_at in dirty_rows:
                ws = ensure_utc(raw_ws)
                closed = ws <= cutoff
                if not closed and not include_open:
                    continue

                device = s.get(Device, device_id)
                farm = s.get(Farm, farm_id)
                if device is None or farm is None:
                    s.execute(
                        sa.delete(DirtyWindow).where(
                            DirtyWindow.device_id == device_id,
                            DirtyWindow.window_start == raw_ws,
                        )
                    )
                    s.commit()
                    continue

                tz = get_tz(farm.timezone)
                try:
                    windows = aggregate_window(
                        s,
                        farm_id=farm_id,
                        device_id=device_id,
                        window_start=ws,
                        minutes=minutes,
                    )
                    report.windows_aggregated += 1
                    devices_seen.add(device_id)

                    if not closed:
                        report.open_windows += 1
                        s.commit()
                        continue

                    we = ws + timedelta(minutes=minutes)
                    by_plot: dict[str | None, list[SensorWindow]] = defaultdict(list)
                    for w in windows:
                        by_plot[w.plot_id].append(w)

                    for plot_id, plot_windows in by_plot.items():
                        reasons = window_missing_reasons(
                            s,
                            device_id,
                            ws,
                            we,
                            {w.sensor_name for w in plot_windows if w.count > 0},
                        )
                        draft = build_window_document(
                            device_label=device.external_device_id,
                            windows=plot_windows,
                            tz=tz,
                            reasons=reasons,
                        )
                        if draft:
                            store.upsert_source(
                                farm_id=farm_id,
                                plot_id=plot_id,
                                source_type="sensor_window",
                                source_id=window_source_id(device_id, ws, plot_id),
                                drafts=[draft],
                            )
                            report.windows_indexed += 1

                    # Clear dirty flag ONLY if no late reading arrived while we were aggregating
                    s.execute(
                        sa.delete(DirtyWindow).where(
                            DirtyWindow.device_id == device_id,
                            DirtyWindow.window_start == raw_ws,
                            DirtyWindow.marked_at == marked_at,
                        )
                    )
                    days_to_rollup.add((device_id, local_date(ws, tz)))
                    s.commit()
                except Exception as exc:
                    s.rollback()
                    err_msg = f"{device_id}@{ws.isoformat()}: {type(exc).__name__}: {exc}"
                    report.errors.append(err_msg)
                    log.exception("Dirty window aggregation failed: %s", err_msg)
                    s.execute(
                        sa.update(DirtyWindow)
                        .where(DirtyWindow.device_id == device_id, DirtyWindow.window_start == raw_ws)
                        .values(retry_count=DirtyWindow.retry_count + 1, last_error=err_msg[:500])
                    )
                    s.commit()

            rollup_svc = DailyRollupService(
                session=s,
                embedder=self.embedder,
                llm=self.llm,
                window_minutes=minutes,
                ingest_grace_seconds=self.settings.ingest_grace_seconds,
                llm_digest_enabled=self.settings.llm_digest_enabled,
            )
            for device_id, day in sorted(days_to_rollup):
                device = s.get(Device, device_id)
                if device is None:
                    continue
                farm = s.get(Farm, device.farm_id)
                tz = get_tz(farm.timezone if farm else self.settings.default_timezone)
                try:
                    res = rollup_svc.rollup_day(device=device, day=day, tz=tz, now=ref_now)
                    report.days_rolled_up += 1 if res["daily_rows"] else 0
                    report.digests_written += int(res["digests_written"])
                    s.commit()
                except Exception as exc:
                    s.rollback()
                    report.errors.append(f"daily {device_id}@{day}: {type(exc).__name__}: {exc}")

            cov_svc = CoverageService(s)
            for device_id in sorted(devices_seen):
                device = s.get(Device, device_id)
                if device is not None:
                    cov_svc.refresh_device_coverage(device=device, now=ref_now)
                    s.commit()

        return report

    def pending_count(self) -> int:
        with self.session_factory() as s:
            return int(s.scalar(sa.select(sa.func.count()).select_from(DirtyWindow)) or 0)

    def query_sensor_summary_with_partial(
        self,
        session: Session,
        *,
        farm_id: str,
        sensor_name: str,
        start_time: datetime,
        end_time: datetime,
        plot_id: str | None = None,
    ) -> dict | None:
        """Combine precomputed SensorWindow rows with live raw readings from any unaggregated tail."""
        start_u = ensure_utc(start_time)
        end_u = ensure_utc(end_time)

        win_conds = [
            SensorWindow.farm_id == farm_id,
            SensorWindow.sensor_name == sensor_name,
            SensorWindow.window_start < end_u,
            SensorWindow.window_end > start_u,
            SensorWindow.count > 0,
        ]
        if plot_id is not None:
            win_conds.append(SensorWindow.plot_id == plot_id)

        windows = list(
            session.scalars(
                sa.select(SensorWindow).where(*win_conds).order_by(SensorWindow.window_start.asc())
            ).all()
        )

        # Determine covered window ranges so we include raw tail readings not yet closed/aggregated
        covered_ranges = [(ensure_utc(w.window_start), ensure_utc(w.window_end)) for w in windows]
        raw_conds = [
            SensorReading.farm_id == farm_id,
            SensorReading.sensor_name == sensor_name,
            SensorReading.quality_status == "ok",
            SensorReading.value.is_not(None),
            SensorReading.recorded_at >= start_u,
            SensorReading.recorded_at < end_u,
        ]
        if plot_id is not None:
            raw_conds.append(SensorReading.plot_id == plot_id)

        raw_rows = session.execute(
            sa.select(SensorReading.device_id, SensorReading.recorded_at, SensorReading.value)
            .where(*raw_conds)
            .order_by(SensorReading.recorded_at.asc(), SensorReading.id.asc())
        ).all()

        timelines = build_collection_timelines(
            session, {dev_id for dev_id, _, _ in raw_rows}, up_to=end_u
        )
        uncovered_pts: list[tuple[datetime, float]] = []
        for dev_id, rec_at, val in raw_rows:
            ts = ensure_utc(rec_at)
            if not any(ws <= ts < we for ws, we in covered_ranges):
                if timelines[dev_id].is_sensor_enabled_at(sensor_name, ts)[0]:
                    uncovered_pts.append((ts, float(val)))

        if not windows and not uncovered_pts:
            return None

        total_count = sum(w.count for w in windows) + len(uncovered_pts)
        if total_count == 0:
            return None

        weighted_sum = sum((w.avg_value or 0.0) * w.count for w in windows) + sum(v for _, v in uncovered_pts)
        all_mins: list[tuple[float, datetime]] = [
            (float(w.min_value), ensure_utc(w.min_ts))
            for w in windows
            if w.min_value is not None and w.min_ts is not None
        ] + [(v, ts) for ts, v in uncovered_pts]
        all_maxs: list[tuple[float, datetime]] = [
            (float(w.max_value), ensure_utc(w.max_ts))
            for w in windows
            if w.max_value is not None and w.max_ts is not None
        ] + [(v, ts) for ts, v in uncovered_pts]

        chronological_ends: list[tuple[datetime, float]] = [
            (ensure_utc(w.first_ts), float(w.first_value))
            for w in windows
            if w.first_ts is not None and w.first_value is not None
        ] + [
            (ensure_utc(w.last_ts), float(w.last_value))
            for w in windows
            if w.last_ts is not None and w.last_value is not None
        ] + uncovered_pts

        min_val, min_ts = min(all_mins, key=lambda item: item[0])
        max_val, max_ts = max(all_maxs, key=lambda item: item[0])
        chronological_ends.sort(key=lambda item: item[0])

        return {
            "sensor_name": sensor_name,
            "unit": get_sensor_definition(sensor_name).unit,
            "count": total_count,
            "window_count": len(windows),
            "includes_partial_open_readings": bool(uncovered_pts),
            "open_readings_count": len(uncovered_pts),
            "avg_value": round(weighted_sum / total_count, 4),
            "min_value": min_val,
            "min_ts": min_ts.isoformat(),
            "max_value": max_val,
            "max_ts": max_ts.isoformat(),
            "first_value": chronological_ends[0][1],
            "first_ts": chronological_ends[0][0].isoformat(),
            "last_value": chronological_ends[-1][1],
            "last_ts": chronological_ends[-1][0].isoformat(),
        }
