"""Daily rollup persistence (`sensor_daily`) and Layer 2/3 knowledge generation."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.domain.timeutil import day_bounds, day_part, ensure_utc
from app.infrastructure.database.models import Device, KnowledgeChunk, SensorDaily, SensorWindow
from app.infrastructure.providers.llm import LLMCallError, LLMUnavailableError, TextGenerationProvider
from app.knowledge.embeddings import EmbeddingProvider
from app.knowledge.store import KnowledgeStore
from app.processing.coverage import day_switch_lines, sessions_document
from app.processing.document_generation import build_daily_document, build_llm_digest, daily_source_id

log = logging.getLogger(__name__)


class DailyRollupService:
    """Computes deterministic daily rollups in ``sensor_daily`` and indexes daily summaries."""

    def __init__(
        self,
        *,
        session: Session,
        embedder: EmbeddingProvider,
        llm: TextGenerationProvider,
        window_minutes: int,
        ingest_grace_seconds: int,
        llm_digest_enabled: bool = False,
    ) -> None:
        self.s = session
        self.embedder = embedder
        self.llm = llm
        self.window_minutes = window_minutes
        self.ingest_grace_seconds = ingest_grace_seconds
        self.llm_digest_enabled = llm_digest_enabled
        self.store = KnowledgeStore(session, embedder)

    def rollup_day(
        self,
        *,
        device: Device,
        day: date,
        tz: ZoneInfo,
        now: datetime,
    ) -> dict:
        ref_now = ensure_utc(now)
        start, end = day_bounds(day, tz)
        cutoff = ref_now - timedelta(minutes=self.window_minutes, seconds=self.ingest_grace_seconds)

        windows = list(
            self.s.scalars(
                sa.select(SensorWindow)
                .where(
                    SensorWindow.device_id == device.id,
                    SensorWindow.window_start >= start,
                    SensorWindow.window_start < end,
                    SensorWindow.window_start <= cutoff,
                )
                .order_by(SensorWindow.window_start.asc())
            ).all()
        )
        if not windows:
            return {"daily_rows": 0, "chunks_written": 0, "digests_written": 0}

        # Group into sensor_daily rows per (plot_id, sensor_name)
        grouped: dict[tuple[str | None, str], list[SensorWindow]] = defaultdict(list)
        by_plot: dict[str | None, list[SensorWindow]] = defaultdict(list)
        for w in windows:
            grouped[(w.plot_id, w.sensor_name)].append(w)
            by_plot[w.plot_id].append(w)

        daily_rows = 0
        for (plot_id, sensor_name), sensor_wins in grouped.items():
            valid_wins = [w for w in sensor_wins if w.count > 0 and w.avg_value is not None]
            reading_count = sum(w.count for w in valid_wins)
            plot_scope_key = plot_id or ""

            existing = self.s.scalar(
                sa.select(SensorDaily).where(
                    SensorDaily.device_id == device.id,
                    SensorDaily.sensor_name == sensor_name,
                    SensorDaily.summary_date == day,
                    SensorDaily.plot_scope_key == plot_scope_key,
                )
            )
            if existing is None:
                existing = SensorDaily(
                    farm_id=device.farm_id,
                    plot_id=plot_id,
                    plot_scope_key=plot_scope_key,
                    device_id=device.id,
                    sensor_name=sensor_name,
                    summary_date=day,
                )
                self.s.add(existing)

            existing.unit = sensor_wins[0].unit
            existing.window_count = len(sensor_wins)
            existing.reading_count = reading_count

            if valid_wins and reading_count > 0:
                total_sum = sum((w.avg_value or 0.0) * w.count for w in valid_wins)
                lo_win = min(valid_wins, key=lambda w: float(w.min_value if w.min_value is not None else float("inf")))
                hi_win = max(valid_wins, key=lambda w: float(w.max_value if w.max_value is not None else float("-inf")))
                existing.avg_value = total_sum / reading_count
                existing.min_value = lo_win.min_value
                existing.max_value = hi_win.max_value
                existing.min_ts = lo_win.min_ts
                existing.max_ts = hi_win.max_ts
                existing.quality_status = (
                    "ok"
                    if len(valid_wins) == len(sensor_wins) and all(w.quality_status == "ok" for w in valid_wins)
                    else "partial"
                )

                part_buckets: dict[str, list[SensorWindow]] = defaultdict(list)
                for w in valid_wins:
                    part_buckets[day_part(w.window_start.astimezone(tz))].append(w)
                existing.day_part_stats = {
                    part: {
                        "count": sum(pw.count for pw in pwins),
                        "avg": round(
                            sum((pw.avg_value or 0.0) * pw.count for pw in pwins)
                            / sum(pw.count for pw in pwins),
                            4,
                        ),
                    }
                    for part, pwins in part_buckets.items()
                }
            else:
                existing.avg_value = None
                existing.min_value = None
                existing.max_value = None
                existing.min_ts = None
                existing.max_ts = None
                existing.quality_status = sensor_wins[0].quality_status
                existing.day_part_stats = {}

            existing.coverage_metadata = {
                "valid_windows": len(valid_wins),
                "total_windows": len(sensor_wins),
            }
            daily_rows += 1

        self.s.flush()

        switch_notes = day_switch_lines(self.s, device.id, day, tz, ref_now)
        chunks_written = 0
        digests_written = 0

        for plot_id, plot_wins in by_plot.items():
            src_id = daily_source_id(device.id, day, plot_id)
            daily_draft = build_daily_document(
                device_label=device.external_device_id,
                day=day,
                windows=plot_wins,
                tz=tz,
                switch_lines=switch_notes,
            )
            if daily_draft:
                ids = self.store.upsert_source(
                    farm_id=device.farm_id,
                    plot_id=plot_id,
                    source_type="sensor_daily",
                    source_id=src_id,
                    drafts=[daily_draft],
                )
                chunks_written += len(ids)

                day_complete = end <= ref_now
                if day_complete and self.llm_digest_enabled and self.llm.available:
                    existing_digest = self.s.scalar(
                        sa.select(KnowledgeChunk).where(
                            KnowledgeChunk.farm_id == device.farm_id,
                            KnowledgeChunk.source_type == "sensor_digest_llm",
                            KnowledgeChunk.source_id == src_id,
                        )
                    )
                    if not (
                        existing_digest
                        and (existing_digest.meta or {}).get("rollup_hash") == daily_draft.content_hash
                    ):
                        try:
                            digest_draft = build_llm_digest(
                                llm=self.llm,
                                daily=daily_draft,
                                farm_id=device.farm_id,
                                plot_id=plot_id,
                                device_id=device.id,
                                device_label=device.external_device_id,
                                day=day,
                            )
                            self.store.upsert_source(
                                farm_id=device.farm_id,
                                plot_id=plot_id,
                                source_type="sensor_digest_llm",
                                source_id=src_id,
                                drafts=[digest_draft],
                            )
                            digests_written += 1
                        except (LLMUnavailableError, LLMCallError) as exc:
                            log.warning("Optional LLM digest skipped for %s/%s: %s", device.id, day, exc)

        sessions_draft = sessions_document(
            self.s,
            farm_id=device.farm_id,
            device=device,
            day=day,
            tz=tz,
            now=ref_now,
        )
        if sessions_draft:
            ids = self.store.upsert_source(
                farm_id=device.farm_id,
                plot_id=device.default_plot_id,
                source_type="sensor_sessions",
                source_id=daily_source_id(device.id, day),
                drafts=[sessions_draft],
            )
            chunks_written += len(ids)

        return {
            "daily_rows": daily_rows,
            "chunks_written": chunks_written,
            "digests_written": digests_written,
        }
