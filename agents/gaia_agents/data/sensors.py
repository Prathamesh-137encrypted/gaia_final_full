"""Sensor registry shared by tools, templates and charts (mirrors docs/CONTRACTS.md section 2)."""

from __future__ import annotations

from dataclasses import dataclass

STORED_SENSORS: tuple[str, ...] = (
    "temperature", "humidity", "soil_moisture", "soil_moisture_adc", "mq5", "mq6",
)

TOGGLE_FOR_SENSOR = {
    "soil_moisture": "soil_moisture",
    "soil_moisture_adc": "soil_moisture",
    "mq5": "mq5",
    "mq6": "mq6",
}

ALIASES = {
    "temp": "temperature", "temperature_c": "temperature", "temp_c": "temperature",
    "hum": "humidity", "humidity_pct": "humidity", "rh": "humidity",
    "soil": "soil_moisture", "soil_pct": "soil_moisture", "soilmoisture": "soil_moisture",
    "soil_moisture_percent": "soil_moisture", "soil_raw": "soil_moisture_adc", "soil_adc": "soil_moisture_adc",
    "mq-5": "mq5", "mq_5": "mq5", "mq-6": "mq6", "mq_6": "mq6",
}

COVERAGE_STATUSES = ("recorded", "off", "no_reading", "offline", "unknown")
SOURCE_TYPES = (
    "sensor_session", "sensor_window", "sensor_daily", "sensor_event", "diagnosis", "farm_note", "document",
)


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
    unit: str
    valid_min: float
    valid_max: float
    decimals: int = 1
    bands: tuple[Band, ...] = ()
    relative_index: bool = False  # MQ values: never ppm


_MQ_BANDS = (
    Band(None, 300, "baseline", "ok"),
    Band(300, 500, "elevated", "warn"),
    Band(500, None, "high", "bad"),
)

SENSORS: dict[str, SensorSpec] = {
    "temperature": SensorSpec("temperature", "°C", -10, 60, 1, (
        Band(None, 10, "cold", "warn"), Band(10, 18, "cool", "info"), Band(18, 32, "comfortable", "ok"),
        Band(32, 38, "hot", "warn"), Band(38, None, "very_hot", "bad"))),
    "humidity": SensorSpec("humidity", "%", 0, 100, 1, (
        Band(None, 30, "very_dry_air", "warn"), Band(30, 60, "moderate", "ok"),
        Band(60, 85, "humid", "info"), Band(85, None, "very_humid", "bad"))),
    "soil_moisture": SensorSpec("soil_moisture", "%", 0, 100, 1, (
        Band(None, 25, "dry", "warn"), Band(25, 60, "adequate", "ok"),
        Band(60, 80, "moist", "info"), Band(80, None, "saturated", "bad"))),
    "soil_moisture_adc": SensorSpec("soil_moisture_adc", "ADC", 0, 1023, 0),
    "mq5": SensorSpec("mq5", "ADC", 0, 1023, 0, _MQ_BANDS, True),
    "mq6": SensorSpec("mq6", "ADC", 0, 1023, 0, _MQ_BANDS, True),
}


def normalize_sensor(raw: object) -> str | None:
    """Map a model/user-supplied sensor name to a stored sensor key, or None if not allowed."""
    if not isinstance(raw, str):
        return None
    key = raw.strip().lower().replace(" ", "_")
    key = ALIASES.get(key, key)
    return key if key in SENSORS else None


def band_for(sensor: str, value: float) -> Band | None:
    spec = SENSORS.get(sensor)
    if not spec:
        return None
    return next((b for b in spec.bands if b.contains(value)), None)


def unit_for(sensor: str) -> str:
    spec = SENSORS.get(sensor)
    return spec.unit if spec else ""
