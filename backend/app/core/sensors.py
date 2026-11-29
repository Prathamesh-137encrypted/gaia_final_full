"""Sensor registry (contract section 2): keys, units, ranges, bands and toggles."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Band:
    lo: float | None
    hi: float | None
    key: str
    tone: str  # ok | warn | bad | info

    def contains(self, v: float) -> bool:
        return (self.lo is None or v >= self.lo) and (self.hi is None or v < self.hi)


@dataclass(frozen=True)
class SensorSpec:
    key: str
    label: str
    unit: str
    valid_min: float
    valid_max: float
    decimals: int
    toggle: str | None
    bands: tuple[Band, ...] = ()

    def band_for(self, v: float) -> Band | None:
        return next((b for b in self.bands if b.contains(v)), None)


_MQ_BANDS = (Band(None, 300, "baseline", "ok"), Band(300, 500, "elevated", "warn"), Band(500, None, "high", "bad"))

SENSORS: dict[str, SensorSpec] = {
    "temperature": SensorSpec("temperature", "Air temperature", "°C", -10, 60, 1, None, (
        Band(None, 10, "cold", "warn"), Band(10, 18, "cool", "info"), Band(18, 32, "comfortable", "ok"),
        Band(32, 38, "hot", "warn"), Band(38, None, "very_hot", "bad"))),
    "humidity": SensorSpec("humidity", "Relative humidity", "%", 0, 100, 1, None, (
        Band(None, 30, "very_dry_air", "warn"), Band(30, 60, "moderate", "ok"),
        Band(60, 85, "humid", "info"), Band(85, None, "very_humid", "bad"))),
    "soil_moisture": SensorSpec("soil_moisture", "Soil moisture", "%", 0, 100, 1, "soil_moisture", (
        Band(None, 25, "dry", "warn"), Band(25, 60, "adequate", "ok"),
        Band(60, 80, "moist", "info"), Band(80, None, "saturated", "bad"))),
    "soil_moisture_adc": SensorSpec("soil_moisture_adc", "Soil moisture (raw)", "ADC", 0, 1023, 0, "soil_moisture"),
    "mq5": SensorSpec("mq5", "MQ5 gas index", "ADC", 0, 1023, 0, "mq5", _MQ_BANDS),
    "mq6": SensorSpec("mq6", "MQ6 gas index", "ADC", 0, 1023, 0, "mq6", _MQ_BANDS),
}

STORED_SENSORS = tuple(SENSORS)
TOGGLES = ("soil_moisture", "mq5", "mq6")
HOME_SENSORS = ("temperature", "humidity", "soil_moisture", "mq5", "mq6")
GAS_SENSORS = ("mq5", "mq6")


def in_range(sensor: str, value: float) -> bool:
    spec = SENSORS[sensor]
    return spec.valid_min <= value <= spec.valid_max


def toggle_of(sensor: str) -> str | None:
    return SENSORS[sensor].toggle


def sensors_of_toggle(toggle: str) -> list[str]:
    return [s for s, sp in SENSORS.items() if sp.toggle == toggle]


def soil_percent(raw: float, dry: float, wet: float) -> float:
    if dry == wet:
        return 0.0
    pct = (dry - raw) / (dry - wet) * 100.0
    return max(0.0, min(100.0, pct))


def fmt_num(v: float, decimals: int = 1) -> str:
    """63.0 -> '63', 65.8 -> '65.8'."""
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.{decimals}f}"
