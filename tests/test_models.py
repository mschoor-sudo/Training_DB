"""
Tests for SQLAlchemy models: table creation, relationships, and repr.
"""

from datetime import datetime

import pytest

from db.models import Activity, ActivityLap, ActivityStream
from tests.conftest import BASE_TIME, make_activity, make_lap, make_stream_point


class TestActivityModel:
    def test_tables_created(self, engine):
        from sqlalchemy import inspect
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        assert "activities" in tables
        assert "activity_laps" in tables
        assert "activity_streams" in tables

    def test_insert_minimal_activity(self, session):
        row = Activity(
            start_time=BASE_TIME,
            end_time=BASE_TIME,
            duration_seconds=3600,
            sport_type="run",
            name="Test Run",
            sources="garmin",
            source_garmin_id="g001",
        )
        session.add(row)
        session.flush()
        assert row.id is not None

    def test_all_nullable_fields_default_to_none(self, session):
        row = Activity(
            start_time=BASE_TIME,
            end_time=BASE_TIME,
            duration_seconds=1800,
            sport_type="ride",
            name="Test Ride",
            sources="strava",
            source_strava_id="s001",
        )
        session.add(row)
        session.flush()
        assert row.distance_m is None
        assert row.elevation_gain_m is None
        assert row.avg_heart_rate is None
        assert row.max_heart_rate is None
        assert row.avg_power_watts is None
        assert row.avg_cadence is None
        assert row.calories is None
        assert row.avg_speed_ms is None

    def test_created_at_set_automatically(self, session):
        row = Activity(
            start_time=BASE_TIME, end_time=BASE_TIME,
            duration_seconds=0, sport_type="run", name="x", sources="garmin",
        )
        session.add(row)
        session.flush()
        assert row.created_at is not None

    def test_repr(self, session):
        row = Activity(
            start_time=BASE_TIME, end_time=BASE_TIME,
            duration_seconds=3600, sport_type="run", name="x",
            sources="garmin", source_garmin_id="g1",
        )
        session.add(row)
        session.flush()
        r = repr(row)
        assert "run" in r
        assert "garmin" in r

    def test_source_ids_are_unique(self, session):
        from sqlalchemy.exc import IntegrityError
        row1 = Activity(
            start_time=BASE_TIME, end_time=BASE_TIME,
            duration_seconds=0, sport_type="run", name="a",
            sources="garmin", source_garmin_id="DUPLICATE",
        )
        row2 = Activity(
            start_time=BASE_TIME, end_time=BASE_TIME,
            duration_seconds=0, sport_type="run", name="b",
            sources="garmin", source_garmin_id="DUPLICATE",
        )
        session.add(row1)
        session.flush()
        session.add(row2)
        with pytest.raises(IntegrityError):
            session.flush()


class TestActivityLapModel:
    def _insert_parent(self, session) -> Activity:
        row = Activity(
            start_time=BASE_TIME, end_time=BASE_TIME,
            duration_seconds=3600, sport_type="run", name="Run",
            sources="garmin", source_garmin_id="g001",
        )
        session.add(row)
        session.flush()
        return row

    def test_insert_lap(self, session):
        parent = self._insert_parent(session)
        lap = ActivityLap(
            activity_id=parent.id,
            source="garmin",
            lap_index=0,
            distance_m=1000.0,
            duration_seconds=360.0,
            avg_heart_rate=145,
        )
        session.add(lap)
        session.flush()
        assert lap.id is not None

    def test_lap_relationship(self, session):
        parent = self._insert_parent(session)
        for i in range(3):
            session.add(ActivityLap(
                activity_id=parent.id, source="garmin",
                lap_index=i, distance_m=1000.0,
            ))
        session.flush()
        session.refresh(parent)
        assert len(parent.laps) == 3

    def test_lap_cascade_delete(self, session):
        parent = self._insert_parent(session)
        session.add(ActivityLap(activity_id=parent.id, source="garmin", lap_index=0))
        session.flush()
        session.delete(parent)
        session.flush()
        remaining = session.query(ActivityLap).filter_by(activity_id=parent.id).count()
        assert remaining == 0

    def test_lap_repr_shows_pace(self, session):
        parent = self._insert_parent(session)
        lap = ActivityLap(
            activity_id=parent.id, source="garmin",
            lap_index=0, distance_m=1000.0, avg_speed_ms=2.78, avg_heart_rate=145,
        )
        session.add(lap)
        session.flush()
        r = repr(lap)
        assert "min/km" in r


class TestActivityStreamModel:
    def _insert_parent(self, session) -> Activity:
        row = Activity(
            start_time=BASE_TIME, end_time=BASE_TIME,
            duration_seconds=3600, sport_type="run", name="Run",
            sources="garmin", source_garmin_id="g001",
        )
        session.add(row)
        session.flush()
        return row

    def test_insert_stream_point(self, session):
        parent = self._insert_parent(session)
        pt = ActivityStream(
            activity_id=parent.id, source="garmin",
            time_offset_s=60, heart_rate=148, speed_ms=2.9,
            altitude_m=102.5, lat=52.370, lng=4.895,
        )
        session.add(pt)
        session.flush()
        assert pt.id is not None

    def test_stream_relationship(self, session):
        parent = self._insert_parent(session)
        for t in range(0, 300, 60):
            session.add(ActivityStream(
                activity_id=parent.id, source="garmin", time_offset_s=t,
            ))
        session.flush()
        session.refresh(parent)
        assert len(parent.streams) == 5

    def test_stream_cascade_delete(self, session):
        parent = self._insert_parent(session)
        session.add(ActivityStream(activity_id=parent.id, source="garmin", time_offset_s=0))
        session.flush()
        session.delete(parent)
        session.flush()
        remaining = session.query(ActivityStream).filter_by(activity_id=parent.id).count()
        assert remaining == 0
