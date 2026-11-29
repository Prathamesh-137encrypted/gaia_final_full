"""Seed local development farmer, multi-plot farm, and rover credentials."""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings, get_settings
from app.infrastructure.database.base import utcnow
from app.infrastructure.database.models import Device
from app.infrastructure.database.repositories import FarmRepository, PlotRepository, UserRepository
from app.infrastructure.database.session import create_db_engine, create_test_schema, make_session_factory
from app.infrastructure.providers.llm import UnconfiguredTextProvider
from app.ingestion.device_auth import generate_device_token, hash_device_secret
from app.ingestion.telemetry import ReadingIn, RoverStateIn, TelemetryBatchIn, TelemetryIngestionService
from app.knowledge.embeddings import UnconfiguredEmbeddingProvider
from app.knowledge.store import ChunkDraft, KnowledgeStore
from app.processing.aggregation import AggregationService
from app.processing.collection import SensorCollectionService
from app.processing.coverage import CoverageService


def seed_development_data(
    settings: Settings | None = None,
    *,
    engine=None,
) -> dict[str, str | None]:
    """Seed local development farmer, plots, synthetic telemetry history, coverage, and notes."""
    cfg = settings or get_settings()
    if cfg.gaia_env not in {"development", "test"}:
        raise RuntimeError("seed_dev_data.py is strictly restricted to development/test environments.")

    db_engine = engine or create_db_engine(cfg)
    if db_engine.dialect.name == "sqlite":
        create_test_schema(db_engine)
    session_factory = make_session_factory(db_engine)

    issued_token: str | None = None
    with session_factory() as s:
        users = UserRepository(s)
        farms = FarmRepository(s)
        plots = PlotRepository(s)

        user = users.get_by_email("farmer@example.local")
        if user is None:
            user = users.create(
                user_id="dev_farmer_1",
                email="farmer@example.local",
                display_name="Demo Farmer",
                preferred_language="mr",
            )

        existing_farms = farms.list_for_user(user.id)
        if existing_farms:
            farm = existing_farms[0][0]
        else:
            farm, _ = farms.create_with_owner(
                owner_user_id=user.id,
                farm_id="farm_demo_1",
                name="Sahyadri Demo Farm",
                region="Pune, Maharashtra, India",
                latitude=18.5204,
                longitude=73.8567,
                timezone="Asia/Kolkata",
            )

        farm_plots = plots.list_for_farm(farm.id)
        if not farm_plots:
            plot_north = plots.create(
                plot_id="plot_north_1",
                farm_id=farm.id,
                name="North Cotton Block",
                crop_name="Cotton",
                area_ha=1.5,
                latitude=18.5208,
                longitude=73.8570,
            )
            plot_south = plots.create(
                plot_id="plot_south_2",
                farm_id=farm.id,
                name="South Tomato Block",
                crop_name="Tomato",
                area_ha=0.8,
                latitude=18.5198,
                longitude=73.8561,
            )
        else:
            plot_north = farm_plots[0]
            plot_south = farm_plots[1] if len(farm_plots) > 1 else farm_plots[0]

        dev = s.query(Device).filter_by(external_device_id="rover_001").first()
        if dev is None:
            issued_token = generate_device_token()
            cred_hash, cred_prefix = hash_device_secret(issued_token)
            dev = Device(
                id="dev_rover_001",
                farm_id=farm.id,
                default_plot_id=plot_north.id,
                external_device_id="rover_001",
                device_type="rover",
                name="GAIA Rover 001",
                status="active",
                credential_hash=cred_hash,
                credential_prefix=cred_prefix,
                firmware_version="1.0.0-dev",
            )
            s.add(dev)
            s.flush()

            now = utcnow()
            yesterday_base = (now - timedelta(hours=24)).replace(minute=0, second=0, microsecond=0)
            collection = SensorCollectionService(s)
            collection.initialize_device_collection(
                device=dev,
                effective_at=now - timedelta(hours=30),
            )
            # Yesterday active collection window (synthetic fixture for window + daily rollup testing)
            collection.update_collection(
                device=dev,
                sensors={"soil_moisture": True},
                event_source="mobile_app",
                effective_at=yesterday_base - timedelta(minutes=10),
                actor_user_id=user.id,
            )

            ingest = TelemetryIngestionService(s, cfg)
            ingest.ingest_batch(
                device=dev,
                batch=TelemetryBatchIn(
                    device_id="rover_001",
                    batch_id="seed_batch_yesterday_1",
                    plot_id=plot_north.id,
                    sensor_switches={"dht11": True},
                    readings=[
                        ReadingIn(
                            ts=yesterday_base + timedelta(minutes=5),
                            values={
                                "temperature": 27.8,
                                "humidity": 74.0,
                                "soil_moisture": 38.5,
                                "mq5": 128,
                                "mq6": 96,
                                "distance_cm": 34.2,
                                "battery_v": 12.35,
                            },
                            state=RoverStateIn(moving=False, soil_valid=True),
                        ),
                        ReadingIn(
                            ts=yesterday_base + timedelta(minutes=12),
                            values={
                                "temperature": 28.2,
                                "humidity": 72.5,
                                "soil_moisture": 39.2,
                                "mq5": 130,
                                "mq6": 98,
                                "distance_cm": 34.0,
                                "battery_v": 12.34,
                            },
                            state=RoverStateIn(moving=False, soil_valid=True),
                        ),
                    ],
                ),
                received_at=yesterday_base + timedelta(minutes=13),
            )
            ingest.ingest_batch(
                device=dev,
                batch=TelemetryBatchIn(
                    device_id="rover_001",
                    batch_id="seed_batch_yesterday_2",
                    plot_id=plot_north.id,
                    readings=[
                        ReadingIn(
                            ts=yesterday_base + timedelta(minutes=20),
                            values={
                                "temperature": 30.6,
                                "humidity": 66.0,
                                "soil_moisture": 41.0,
                                "mq5": 133,
                                "mq6": 101,
                                "distance_cm": 33.8,
                                "battery_v": 12.30,
                            },
                            state=RoverStateIn(moving=False, soil_valid=True),
                        ),
                    ],
                ),
                received_at=yesterday_base + timedelta(minutes=21),
            )

            # Partial-collection window [yesterday_base+30m, +45m): active reading at +31m, then toggled OFF at +33m
            ingest.ingest_batch(
                device=dev,
                batch=TelemetryBatchIn(
                    device_id="rover_001",
                    batch_id="seed_batch_yesterday_partial_3",
                    plot_id=plot_north.id,
                    readings=[
                        ReadingIn(
                            ts=yesterday_base + timedelta(minutes=31),
                            values={
                                "temperature": 30.8,
                                "humidity": 65.5,
                                "soil_moisture": 41.2,
                                "mq5": 133,
                                "mq6": 100,
                                "distance_cm": 33.8,
                                "battery_v": 12.29,
                            },
                            state=RoverStateIn(moving=False, soil_valid=True),
                        ),
                    ],
                ),
                received_at=yesterday_base + timedelta(minutes=31, seconds=5),
            )
            collection.update_collection(
                device=dev,
                sensors={"soil_moisture": False},
                event_source="mobile_app",
                effective_at=yesterday_base + timedelta(minutes=33),
                actor_user_id=user.id,
            )
            ingest.ingest_batch(
                device=dev,
                batch=TelemetryBatchIn(
                    device_id="rover_001",
                    batch_id="seed_batch_yesterday_off_4",
                    plot_id=plot_north.id,
                    readings=[
                        ReadingIn(
                            ts=yesterday_base + timedelta(minutes=38),
                            values={
                                "temperature": 31.1,
                                "humidity": 64.0,
                                "soil_moisture": 0.0,
                                "mq5": 134,
                                "mq6": 100,
                                "distance_cm": 33.7,
                                "battery_v": 12.28,
                            },
                            state=RoverStateIn(moving=True, soil_valid=False),
                        ),
                    ],
                ),
                received_at=yesterday_base + timedelta(minutes=39),
            )

            # Re-enable soil_moisture for current-day closed window + open tail reading
            collection.update_collection(
                device=dev,
                sensors={"soil_moisture": True},
                event_source="mobile_app",
                effective_at=now - timedelta(minutes=45),
                actor_user_id=user.id,
            )
            ingest.ingest_batch(
                device=dev,
                batch=TelemetryBatchIn(
                    device_id="rover_001",
                    batch_id="seed_batch_001",
                    plot_id=plot_north.id,
                    sensor_switches={"dht11": True},
                    readings=[
                        ReadingIn(
                            ts=now - timedelta(minutes=35),
                            values={
                                "temperature": 29.0,
                                "humidity": 70.0,
                                "soil_moisture": 42.0,
                                "mq5": 134,
                                "mq6": 101,
                                "distance_cm": 33.5,
                                "battery_v": 12.22,
                            },
                            state=RoverStateIn(moving=False, soil_valid=True),
                        ),
                        ReadingIn(
                            ts=now - timedelta(minutes=8),
                            values={
                                "temperature": 29.4,
                                "humidity": 71.0,
                                "soil_moisture": 42.5,
                                "mq5": 135,
                                "mq6": 102,
                                "distance_cm": 33.4,
                                "battery_v": 12.20,
                            },
                            state=RoverStateIn(moving=False, soil_valid=True),
                        ),
                    ],
                ),
                received_at=now - timedelta(minutes=8),
            )
            CoverageService(s).refresh_device_coverage(device=dev, now=now)

            embedder = UnconfiguredEmbeddingProvider()
            store = KnowledgeStore(s, embedder)
            store.upsert_source(
                farm_id=farm.id,
                plot_id=plot_north.id,
                source_type="farm_note",
                source_id="dev_synthetic_note_1",
                drafts=[
                    ChunkDraft(
                        title="[DEV SYNTHETIC FIXTURE] North Cotton Scouting Note",
                        content=(
                            "[DEV SYNTHETIC FIXTURE] Sample scouting observation for development testing: "
                            "water-soaked angular leaf spots noted on lower canopy leaves in North Cotton Block "
                            "after humid morning conditions; sample irrigation check logged."
                        ),
                        time_start=yesterday_base,
                        time_end=now,
                        language="en",
                        meta={"fixture": True, "crop": "Cotton"},
                    )
                ],
            )
            store.upsert_source(
                farm_id=farm.id,
                plot_id=plot_south.id,
                source_type="farm_note",
                source_id="dev_synthetic_note_2",
                drafts=[
                    ChunkDraft(
                        title="[DEV SYNTHETIC FIXTURE] दक्षिण टोमॅटो ब्लॉक नोंद",
                        content=(
                            "[DEV SYNTHETIC FIXTURE] विकास चाचणीसाठी नमुना नोंद: पहाटे दव आणि आर्द्रता जास्त "
                            "असल्यामुळे पानांची पाहणी केली."
                        ),
                        time_start=yesterday_base,
                        time_end=now,
                        language="mr",
                        meta={"fixture": True, "crop": "Tomato"},
                    )
                ],
            )
        s.commit()
        user_id, farm_id, plot_id = user.id, farm.id, plot_north.id

    AggregationService(
        session_factory=session_factory,
        embedder=UnconfiguredEmbeddingProvider(),
        llm=UnconfiguredTextProvider(),
        settings=cfg,
    ).process_dirty_windows(now=utcnow())

    return {
        "user_id": user_id,
        "farm_id": farm_id,
        "plot_id": plot_id,
        "device_id": "dev_rover_001",
        "external_device_id": "rover_001",
        "issued_token": issued_token,
    }


def main() -> int:
    res = seed_development_data()
    print(f"Seeded user={res['user_id']} farm={res['farm_id']} plot={res['plot_id']} device={res['external_device_id']}")
    if res["issued_token"]:
        print(f"One-time device token for rover_001 (save safely): {res['issued_token']}")
    else:
        print("Device rover_001 already exists; credential unchanged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
