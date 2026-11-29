from .aggregation import AggregationReport, AggregationService, aggregate_window
from .coverage import (
    CoverageService,
    CoverageSpan,
    CoverageTracker,
    day_switch_lines,
    describe_toggle_coverage,
    sessions_document,
    window_missing_reasons,
)
from .daily_rollup import DailyRollupService
from .document_generation import (
    build_daily_document,
    build_llm_digest,
    build_window_document,
    daily_source_id,
    window_source_id,
)
from .embedding_jobs import EmbeddingJobProcessor

__all__ = [
    "AggregationReport",
    "AggregationService",
    "CoverageService",
    "CoverageSpan",
    "CoverageTracker",
    "DailyRollupService",
    "EmbeddingJobProcessor",
    "aggregate_window",
    "build_daily_document",
    "build_llm_digest",
    "build_window_document",
    "daily_source_id",
    "day_switch_lines",
    "describe_toggle_coverage",
    "sessions_document",
    "window_missing_reasons",
    "window_source_id",
]
