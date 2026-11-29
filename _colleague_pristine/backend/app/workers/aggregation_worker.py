"""Dirty-window sensor aggregation & daily rollup background task."""

from __future__ import annotations

from app.processing.aggregation import AggregationService
from app.workers.base import WorkerTask


class AggregationWorkerTask(WorkerTask):
    name = "aggregation"

    def __init__(self, aggregation: AggregationService) -> None:
        self.aggregation = aggregation

    def run_once(self) -> dict:
        report = self.aggregation.process_dirty_windows(include_open=True)
        return report.to_dict()
