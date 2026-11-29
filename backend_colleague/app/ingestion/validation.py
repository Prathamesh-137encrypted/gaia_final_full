"""Telemetry reading and rover-state validation rules."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.sensors import get_sensor_definition


@dataclass(frozen=True)
class ValidatedReadingValue:
    sensor_name: str
    value: float | None
    unit: str
    quality_status: str
    calibration_version: str
    metadata: dict


def is_soil_probe_valid(
    *,
    moving: bool | None,
    soil_valid: bool | None,
) -> bool:
    """Evaluate independent soil measurement quality (rover movement / explicit quality flag).

    Does not depend on mechanical arm deployment status; software collection filtering is
    enforced separately against active/historical sensor collection toggles.
    """
    if soil_valid is not None:
        return bool(soil_valid)
    if moving:
        return False
    return True


def validate_sensor_value(
    *,
    canonical_key: str,
    raw_value: float | int | None,
    explicit_quality: str | None = None,
    soil_probe_ok: bool = True,
) -> tuple[ValidatedReadingValue | None, str | None]:
    """Validate one observation value against registry bounds and quality semantics.

    Returns ``(ValidatedReadingValue, warning_or_error)``.
    Missing or non-finite values are rejected (never coerced to 0.0).
    """
    spec = get_sensor_definition(canonical_key)

    if explicit_quality is not None and explicit_quality != "ok":
        if explicit_quality not in {"off", "no_reading", "offline", "unknown", "invalid"}:
            return None, f"unsupported quality_status {explicit_quality!r} for {canonical_key}"
        return (
            ValidatedReadingValue(
                sensor_name=canonical_key,
                value=None,
                unit=spec.unit,
                quality_status=explicit_quality,
                calibration_version=spec.calibration_version,
                metadata={**spec.calibration_metadata(), "missing_reason": explicit_quality},
            ),
            None,
        )

    if raw_value is None:
        return None, f"{canonical_key}: null sensor value skipped (never stored as 0)"

    try:
        numeric = float(raw_value)
    except (TypeError, ValueError):
        return None, f"{canonical_key}: non-numeric value {raw_value!r}"

    if not math.isfinite(numeric):
        return None, f"{canonical_key}: non-finite float rejected"

    if not (spec.valid_min <= numeric <= spec.valid_max):
        return (
            None,
            f"{canonical_key}={numeric} outside valid range [{spec.valid_min}, {spec.valid_max}]",
        )

    if canonical_key in {"soil_moisture", "soil_moisture_adc"} and not soil_probe_ok:
        return None, f"{canonical_key} dropped: rover moving or independent soil quality flag false"

    return (
        ValidatedReadingValue(
            sensor_name=canonical_key,
            value=numeric,
            unit=spec.unit,
            quality_status="ok",
            calibration_version=spec.calibration_version,
            metadata=spec.calibration_metadata(),
        ),
        None,
    )
