"""
Shared pytest fixtures for Training DB tests.

All DB tests use an in-memory SQLite instance — no files created,
no credentials required, fully isolated per test function.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from connectors.base import NormalizedActivity
from db.models import Base


# ---------------------------------------------------------------------------
# Database fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def engine():
    """Fresh in-memory SQLite engine with all tables created."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def session(engine):
    """Transactional session that is rolled back after each test."""
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    sess = SessionLocal()
    yield sess
    sess.rollback()
    sess.close()


# ---------------------------------------------------------------------------
# Sample NormalizedActivity factories
# ---------------------------------------------------------------------------

BASE_TIME = datetime(2024, 6, 1, 8, 0, 0)  # 2024-06-01 08:00:00 UTC


def make_activity(
    source: str = "garmin",
    source_id: str = "g001",
    sport_type: str = "run",
    start_offset_minutes: int = 0,
    duration_seconds: int = 3600,
    name: str = "Morning Run",
    distance_m: float | None = 10000.0,
    elevation_gain_m: float | None = 50.0,
    avg_heart_rate: int | None = 145,
    max_heart_rate: int | None = 172,
    avg_power_watts: int | None = None,
    avg_cadence: int | None = 170,
    calories: int | None = 600,
    avg_speed_ms: float | None = 2.78,
) -> NormalizedActivity:
    start = BASE_TIME + timedelta(minutes=start_offset_minutes)
    end = start + timedelta(seconds=duration_seconds)
    return NormalizedActivity(
        start_time=start,
        end_time=end,
        duration_seconds=duration_seconds,
        sport_type=sport_type,
        name=name,
        source=source,
        source_id=source_id,
        distance_m=distance_m,
        elevation_gain_m=elevation_gain_m,
        avg_heart_rate=avg_heart_rate,
        max_heart_rate=max_heart_rate,
        avg_power_watts=avg_power_watts,
        avg_cadence=avg_cadence,
        calories=calories,
        avg_speed_ms=avg_speed_ms,
    )


def make_lap(
    lap_index: int = 0,
    distance_m: float = 1000.0,
    duration_seconds: float = 360.0,
    avg_heart_rate: int | None = 148,
    max_heart_rate: int | None = 162,
    avg_speed_ms: float | None = 2.78,
    avg_cadence: int | None = 172,
    elevation_gain_m: float | None = 5.0,
) -> dict:
    return {
        "lap_index": lap_index,
        "start_time": BASE_TIME + timedelta(seconds=lap_index * duration_seconds),
        "duration_seconds": duration_seconds,
        "distance_m": distance_m,
        "avg_heart_rate": avg_heart_rate,
        "max_heart_rate": max_heart_rate,
        "avg_speed_ms": avg_speed_ms,
        "max_speed_ms": avg_speed_ms + 0.3 if avg_speed_ms else None,
        "avg_cadence": avg_cadence,
        "avg_power_watts": None,
        "elevation_gain_m": elevation_gain_m,
        "elevation_loss_m": None,
        "calories": 60,
    }


def make_stream_point(time_offset_s: int = 0) -> dict:
    return {
        "time_offset_s": time_offset_s,
        "heart_rate": 145 + (time_offset_s // 60),
        "speed_ms": 2.78,
        "cadence": 170,
        "altitude_m": 100.0 + time_offset_s * 0.01,
        "distance_m": float(time_offset_s) * 2.78,
        "grade_pct": 0.5,
        "power_watts": None,
        "lat": 52.370 + time_offset_s * 0.00001,
        "lng": 4.895 + time_offset_s * 0.00001,
    }
