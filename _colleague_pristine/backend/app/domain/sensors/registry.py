"""Centralized sensor registry, calibration metadata, normalization aliases, and validity rules.

Preserves and extends the reference GAIA sensor specification while keeping raw uncalibrated
measurements (MQ-2/MQ-5/MQ-6 ADC, optional raw soil ADC) strictly distinct from calibrated values.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

CalibrationStatus = Literal[
    "sensor_native",
    "uncalibrated_raw_adc",
    "firmware_calibrated_or_pct",
    "custom_calibrated",
    "unregistered",
]


@dataclass(frozen=True)
class Band:
    """Agronomic interpretation band (never replaces exact raw/windowed numerical records)."""

    lo: float | None
    hi: float | None
    label: str
    note: str = ""

    def contains(self, value: float) -> bool:
        return (self.lo is None or value >= self.lo) and (self.hi is None or value < self.hi)


@dataclass(frozen=True)
class SensorDefinition:
    """Canonical sensor definition used by ingestion, aggregation, knowledge, and APIs."""

    key: str
    label: str
    unit: str
    hardware: str
    description: str
    valid_min: float
    valid_max: float
    numeric_type: Literal["float", "int"] = "float"
    decimals: int = 1
    aggregatable: bool = True
    rag_relevant: bool = True
    percent_scale: bool = False
    calibration_status: CalibrationStatus = "sensor_native"
    calibration_version: str = "native-v1"
    missing_semantics: str = "Preserve NULL / explicit quality_status; never coalesce missing readings to 0."
    keywords: tuple[str, ...] = ()
    bands: tuple[Band, ...] = field(default_factory=tuple)

    def fmt(self, value: float) -> str:
        return f"{value:.{self.decimals}f}"

    def with_unit(self, value: float) -> str:
        sep = "" if self.unit in ("%", "°C") else " "
        return f"{self.fmt(value)}{sep}{self.unit}".strip()

    def band_for(self, value: float) -> Band | None:
        return next((b for b in self.bands if b.contains(value)), None)

    def calibration_metadata(self) -> dict:
        return {
            "hardware": self.hardware,
            "calibration_status": self.calibration_status,
            "calibration_version": self.calibration_version,
            "unit": self.unit,
            "missing_semantics": self.missing_semantics,
        }


_MQ_CALIBRATION_NOTE = (
    "Raw 10-bit ADC value from an uncalibrated MQ sensor; treat as a relative gas index, "
    "not a ppm concentration (no documented calibration curve configured)."
)

SENSORS: dict[str, SensorDefinition] = {
    "temperature": SensorDefinition(
        key="temperature",
        label="Air temperature",
        unit="°C",
        hardware="DHT11",
        description="Air temperature around the rover (DHT11, ±2 °C).",
        valid_min=-10.0,
        valid_max=60.0,
        numeric_type="float",
        decimals=1,
        rag_relevant=True,
        calibration_status="sensor_native",
        calibration_version="dht11-c-v1",
        keywords=("temperature", "temp", "hot", "heat", "cold", "warm", "cool", "celsius", "degree"),
        bands=(
            Band(None, 10, "cold", "cold stress is possible for most warm-season crops"),
            Band(10, 18, "cool", "slower growth for warm-season crops"),
            Band(18, 32, "comfortable", "within the comfortable range for most crops"),
            Band(32, 38, "hot", "heat stress possible, especially with low soil moisture"),
            Band(38, None, "very hot", "high heat stress risk; flower and fruit drop likely"),
        ),
    ),
    "humidity": SensorDefinition(
        key="humidity",
        label="Relative humidity",
        unit="%",
        hardware="DHT11",
        description="Relative air humidity (DHT11, ±5 %).",
        valid_min=0.0,
        valid_max=100.0,
        numeric_type="float",
        decimals=0,
        rag_relevant=True,
        percent_scale=True,
        calibration_status="sensor_native",
        calibration_version="dht11-rh-v1",
        keywords=("humid", "humidity", "damp", "muggy", "air moisture", "rh"),
        bands=(
            Band(None, 30, "very dry air", "high evaporation and transpiration demand"),
            Band(30, 60, "moderate", "comfortable for most crops"),
            Band(60, 85, "humid", "watch for prolonged leaf wetness"),
            Band(85, None, "very humid", "elevated fungal disease pressure (blights, mildews)"),
        ),
    ),
    "soil_moisture": SensorDefinition(
        key="soil_moisture",
        label="Soil moisture",
        unit="%",
        hardware="Capacitive soil moisture probe",
        description=(
            "Soil moisture percentage reported when firmware/calibration converts probe signal to %. "
            "Software-controlled collection defaults to disabled until enabled for the device."
        ),
        valid_min=0.0,
        valid_max=100.0,
        numeric_type="float",
        decimals=1,
        rag_relevant=True,
        percent_scale=True,
        calibration_status="firmware_calibrated_or_pct",
        calibration_version="soil-pct-firmware-v1",
        missing_semantics="Excluded when software collection toggle is disabled or rover is moving; never store 0% as missing.",
        keywords=("soil", "moisture", "water", "watering", "irrigat", "dry", "wet", "drought"),
        bands=(
            Band(None, 25, "dry", "irrigation is likely needed soon"),
            Band(25, 60, "adequate", "suitable for most crops"),
            Band(60, 80, "moist", "irrigation can usually wait"),
            Band(80, None, "saturated", "waterlogging and root-disease risk"),
        ),
    ),
    "soil_moisture_adc": SensorDefinition(
        key="soil_moisture_adc",
        label="Soil moisture (raw ADC)",
        unit="ADC",
        hardware="Capacitive soil probe (raw ADC)",
        description=(
            "Raw uncalibrated ADC reading from the capacitive soil moisture probe. "
            "Retained raw without fabricating a percentage calibration curve."
        ),
        valid_min=0.0,
        valid_max=4095.0,
        numeric_type="int",
        decimals=0,
        rag_relevant=True,
        calibration_status="uncalibrated_raw_adc",
        calibration_version="raw-adc-v1",
        keywords=("soil adc", "soil raw", "soil probe raw"),
    ),
    "mq2": SensorDefinition(
        key="mq2",
        label="MQ2 gas index (smoke / combustible gases)",
        unit="ADC",
        hardware="MQ2",
        description="Smoke, LPG and combustible-gas sensor. " + _MQ_CALIBRATION_NOTE,
        valid_min=0.0,
        valid_max=1023.0,
        numeric_type="int",
        decimals=0,
        rag_relevant=True,
        calibration_status="uncalibrated_raw_adc",
        calibration_version="raw-10bit-adc-v1",
        keywords=("mq2", "mq-2", "smoke", "combustible", "fire", "burning"),
        bands=(
            Band(None, 300, "baseline", "no unusual smoke or combustible gas signal"),
            Band(300, 500, "elevated", "elevated signal; check for smoke or burning nearby"),
            Band(500, None, "high", "high signal; possible smoke or gas leak"),
        ),
    ),
    "mq5": SensorDefinition(
        key="mq5",
        label="MQ5 gas index (LPG / natural gas / methane)",
        unit="ADC",
        hardware="MQ5",
        description="LPG, natural gas and methane (e.g. biogas, manure) sensor. " + _MQ_CALIBRATION_NOTE,
        valid_min=0.0,
        valid_max=1023.0,
        numeric_type="int",
        decimals=0,
        rag_relevant=True,
        calibration_status="uncalibrated_raw_adc",
        calibration_version="raw-10bit-adc-v1",
        keywords=("mq5", "mq-5", "methane", "natural gas", "biogas", "manure"),
        bands=(
            Band(None, 300, "baseline", "no unusual methane or natural-gas signal"),
            Band(300, 500, "elevated", "elevated signal; possible methane from manure or biogas"),
            Band(500, None, "high", "high signal; investigate possible gas source"),
        ),
    ),
    "mq6": SensorDefinition(
        key="mq6",
        label="MQ6 gas index (LPG / butane / propane)",
        unit="ADC",
        hardware="MQ6",
        description="LPG, butane and propane sensor. " + _MQ_CALIBRATION_NOTE,
        valid_min=0.0,
        valid_max=1023.0,
        numeric_type="int",
        decimals=0,
        rag_relevant=True,
        calibration_status="uncalibrated_raw_adc",
        calibration_version="raw-10bit-adc-v1",
        keywords=("mq6", "mq-6", "lpg", "butane", "propane", "cylinder"),
        bands=(
            Band(None, 300, "baseline", "no unusual LPG signal"),
            Band(300, 500, "elevated", "elevated LPG/butane signal"),
            Band(500, None, "high", "high LPG signal; check for leaks"),
        ),
    ),
    "distance_cm": SensorDefinition(
        key="distance_cm",
        label="Obstacle distance",
        unit="cm",
        hardware="HC-SR04 ultrasonic",
        description="Distance to the nearest obstacle in front of the rover.",
        valid_min=0.0,
        valid_max=500.0,
        numeric_type="float",
        decimals=1,
        rag_relevant=False,
        calibration_status="sensor_native",
        calibration_version="hcsr04-cm-v1",
    ),
    "battery_v": SensorDefinition(
        key="battery_v",
        label="Battery voltage",
        unit="V",
        hardware="Voltage divider",
        description="Rover battery voltage (supported by reference ingestion protocol).",
        valid_min=0.0,
        valid_max=30.0,
        numeric_type="float",
        decimals=2,
        rag_relevant=False,
        calibration_status="sensor_native",
        calibration_version="vdiv-volts-v1",
    ),
}

GAS_SENSORS = ("mq2", "mq5", "mq6")


@dataclass(frozen=True)
class ToggleSpec:
    """A switchable sensor subsystem; one toggle can govern multiple canonical channels."""

    key: str
    label: str
    short: str
    sensors: tuple[str, ...]
    reason_no_reading: str
    software_toggle: bool = False
    default_enabled: bool = True
    description: str = ""


TOGGLES: dict[str, ToggleSpec] = {
    "dht11": ToggleSpec(
        "dht11",
        "DHT11 temperature and humidity sensor",
        "DHT11",
        ("temperature", "humidity"),
        "no valid reading from the sensor",
        software_toggle=False,
        default_enabled=True,
        description="Continuous ambient temperature and humidity telemetry.",
    ),
    "soil_moisture": ToggleSpec(
        "soil_moisture",
        "soil moisture probe",
        "soil probe",
        ("soil_moisture", "soil_moisture_adc"),
        "collection was enabled but no usable reading arrived or the rover was moving",
        software_toggle=True,
        default_enabled=False,
        description="Software-controlled backend acceptance toggle for soil moisture readings (defaults to disabled).",
    ),
    "mq5": ToggleSpec(
        "mq5",
        "MQ5 gas sensor",
        "MQ5",
        ("mq5",),
        "collection was enabled but no valid reading arrived (heater may be warming up)",
        software_toggle=True,
        default_enabled=True,
        description="Software-controlled backend acceptance toggle for MQ-5 combustible gas readings.",
    ),
    "mq6": ToggleSpec(
        "mq6",
        "MQ6 gas sensor",
        "MQ6",
        ("mq6",),
        "collection was enabled but no valid reading arrived (heater may be warming up)",
        software_toggle=True,
        default_enabled=True,
        description="Software-controlled backend acceptance toggle for MQ-6 LPG/butane gas readings.",
    ),
    "mq2": ToggleSpec(
        "mq2",
        "MQ2 gas sensor",
        "MQ2",
        ("mq2",),
        "the heater was still warming up",
        software_toggle=False,
        default_enabled=True,
        description="Optional MQ-2 smoke/gas telemetry channel.",
    ),
}
TOGGLE_ORDER = tuple(TOGGLES)
COLLECTION_TOGGLES: dict[str, ToggleSpec] = {
    key: spec for key, spec in TOGGLES.items() if spec.software_toggle
}

ALIASES: dict[str, str] = {
    "temp": "temperature",
    "temperature_c": "temperature",
    "dht11_temp": "temperature",
    "dht11_temperature": "temperature",
    "air_temperature": "temperature",
    "hum": "humidity",
    "humidity_pct": "humidity",
    "rh": "humidity",
    "dht11_humidity": "humidity",
    "soil": "soil_moisture",
    "soil_pct": "soil_moisture",
    "soilmoisture": "soil_moisture",
    "soil_raw": "soil_moisture_adc",
    "soil_adc": "soil_moisture_adc",
    "soil_moisture_raw": "soil_moisture_adc",
    "mq_2": "mq2",
    "mq_5": "mq5",
    "mq_6": "mq6",
    "distance": "distance_cm",
    "ultrasonic": "distance_cm",
    "ultrasonic_cm": "distance_cm",
    "obstacle_distance": "distance_cm",
    "battery": "battery_v",
    "batt_v": "battery_v",
}

_KEY_RE = re.compile(r"^[a-z0-9_]{1,40}$")


def normalize_sensor_key(raw_key: str, *, allow_unregistered: bool = False) -> str | None:
    """Normalize hardware/alias sensor keys into canonical names.

    Returns ``None`` when the key is syntactically invalid or unregistered (when strict).
    """
    cleaned = raw_key.strip().lower().replace("-", "_").replace(" ", "_")
    canonical = ALIASES.get(cleaned, cleaned)
    if not _KEY_RE.match(canonical):
        return None
    if canonical in SENSORS:
        return canonical
    return canonical if allow_unregistered else None


def is_registered_sensor(canonical_key: str) -> bool:
    return canonical_key in SENSORS


def get_sensor_definition(key: str) -> SensorDefinition:
    spec = SENSORS.get(key)
    if spec:
        return spec
    return SensorDefinition(
        key=key,
        label=key.replace("_", " ").capitalize(),
        unit="",
        hardware="unregistered sensor",
        description=f"Unregistered sensor channel '{key}'.",
        valid_min=-1e9,
        valid_max=1e9,
        decimals=2,
        rag_relevant=False,
        calibration_status="unregistered",
        calibration_version="unregistered",
    )


def toggle_for_sensor(sensor_name: str) -> str | None:
    return next((t.key for t in TOGGLES.values() if sensor_name in t.sensors), None)


def collection_toggle_for_sensor(sensor_name: str) -> ToggleSpec | None:
    """Return the software-controlled collection ToggleSpec governing *sensor_name*, if any."""
    for spec in COLLECTION_TOGGLES.values():
        if sensor_name in spec.sensors or sensor_name == spec.key:
            return spec
    return None


def software_toggle_keys() -> tuple[str, ...]:
    """Return the canonical toggle keys controllable via mobile software toggles."""
    return tuple(COLLECTION_TOGGLES.keys())


def default_collection_state() -> dict[str, bool]:
    """Return initial default ON/OFF collection flags for software-controlled toggles."""
    return {key: spec.default_enabled for key, spec in COLLECTION_TOGGLES.items()}


def normalize_collection_toggle_key(raw_key: str) -> str | None:
    """Resolve a user/API sensor name or toggle key to a supported software toggle key."""
    cleaned = raw_key.strip().lower().replace("-", "_").replace(" ", "_")
    if cleaned in COLLECTION_TOGGLES:
        return cleaned
    canonical = normalize_sensor_key(cleaned, allow_unregistered=False)
    if canonical:
        spec = collection_toggle_for_sensor(canonical)
        if spec:
            return spec.key
    return None


def rag_sensor_keys() -> list[str]:
    return [k for k, s in SENSORS.items() if s.rag_relevant]


def public_sensor_registry() -> list[dict]:
    result: list[dict] = []
    for s in SENSORS.values():
        toggle_key = toggle_for_sensor(s.key)
        toggle_spec = TOGGLES.get(toggle_key) if toggle_key else None
        result.append(
            {
                "key": s.key,
                "label": s.label,
                "unit": s.unit,
                "hardware": s.hardware,
                "description": s.description,
                "numeric_type": s.numeric_type,
                "valid_min": s.valid_min,
                "valid_max": s.valid_max,
                "decimals": s.decimals,
                "aggregatable": s.aggregatable,
                "rag_relevant": s.rag_relevant,
                "calibration_status": s.calibration_status,
                "calibration_version": s.calibration_version,
                "missing_semantics": s.missing_semantics,
                "software_collection_toggle": toggle_spec.software_toggle if toggle_spec else False,
                "collection_toggle_key": toggle_spec.key if toggle_spec and toggle_spec.software_toggle else None,
                "default_collection_enabled": toggle_spec.default_enabled if toggle_spec else True,
                "bands": [{"lo": b.lo, "hi": b.hi, "label": b.label, "note": b.note} for b in s.bands],
            }
        )
    return result
