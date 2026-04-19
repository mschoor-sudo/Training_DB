"""
Tests for sleep tracking:
  - SleepSession model (db/models.py)
  - fetch_sleep connector (connectors/garmin.py)
  - sync logic (sync/sleep_sync.py)
"""

from datetime import datetime, date, timedelta
from unittest.mock import MagicMock, patch

import pytest

from db.models import SleepSession
from sync.sleep_sync import sync_sleep, upsert_sleep


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

BASE_DATE = datetime(2024, 6, 1)  # 2024-06-01 00:00:00 — used as the date field


def make_sleep(
    date_dt: datetime = BASE_DATE,
    source: str = "garmin",
    source_id: str = "garmin-sleep-2024-06-01",
    duration_seconds: int = 25200,
    deep_sleep_seconds: int = 5400,
    light_sleep_seconds: int = 12600,
    rem_sleep_seconds: int = 7200,
    awake_seconds: int = 600,
    awake_count: int = 2,
    sleep_score: int = 78,
    sleep_score_qualifier: str = "GOOD",
    avg_spo2: float = 96.5,
    min_spo2: float = 94.0,
    avg_respiration_rate: float = 15.2,
    avg_stress: float = 24.0,
) -> dict:
    start = datetime(date_dt.year, date_dt.month, date_dt.day, 22, 30, 0)
    end = start + timedelta(seconds=duration_seconds + awake_seconds)
    return {
        "date": date_dt,
        "source": source,
        "source_id": source_id,
        "sleep_start": start,
        "sleep_end": end,
        "duration_seconds": duration_seconds,
        "deep_sleep_seconds": deep_sleep_seconds,
        "light_sleep_seconds": light_sleep_seconds,
        "rem_sleep_seconds": rem_sleep_seconds,
        "awake_seconds": awake_seconds,
        "awake_count": awake_count,
        "sleep_score": sleep_score,
        "sleep_score_qualifier": sleep_score_qualifier,
        "avg_stress": avg_stress,
        "avg_spo2": avg_spo2,
        "min_spo2": min_spo2,
        "avg_respiration_rate": avg_respiration_rate,
        "min_respiration_rate": 13.0,
        "max_respiration_rate": 18.5,
    }


def _make_garmin_sleep_response(date_str: str = "2024-06-01") -> dict:
    """Build a minimal Garmin get_sleep_data() response."""
    y, m, d = map(int, date_str.split("-"))
    start_ts = int(datetime(y, m, d, 22, 30, 0).timestamp() * 1000)
    end_ts = int(datetime(y, m, d + 1 if d < 28 else 1, 6, 45, 0).timestamp() * 1000)
    return {
        "dailySleepDTO": {
            "id": 987654321,
            "calendarDate": date_str,
            "sleepTimeSeconds": 25200,
            "deepSleepSeconds": 5400,
            "lightSleepSeconds": 12600,
            "remSleepSeconds": 7200,
            "awakeSleepSeconds": 600,
            "awakeCount": 2,
            "sleepStartTimestampGMT": start_ts,
            "sleepEndTimestampGMT": end_ts,
            "overallSleepScore": {"value": 78, "qualifierKey": "GOOD"},
            "avgSleepStress": 24.0,
            "averageSpO2Value": 96.5,
            "lowestSpO2Value": 94.0,
            "averageRespirationValue": 15.2,
            "lowestRespirationValue": 13.0,
            "highestRespirationValue": 18.5,
        }
    }


# ---------------------------------------------------------------------------
# SleepSession model
# ---------------------------------------------------------------------------

class TestSleepSessionModel:
    def test_table_created(self, engine):
        from sqlalchemy import inspect
        assert "sleep_sessions" in inspect(engine).get_table_names()

    def test_insert_minimal(self, session):
        row = SleepSession(
            date=BASE_DATE,
            source="garmin",
            source_id="garmin-sleep-001",
            duration_seconds=25200,
            sleep_score=75,
        )
        session.add(row)
        session.flush()
        assert row.id is not None

    def test_nullable_fields_default_to_none(self, session):
        row = SleepSession(date=BASE_DATE, source="garmin", source_id="s001")
        session.add(row)
        session.flush()
        assert row.deep_sleep_seconds is None
        assert row.avg_spo2 is None
        assert row.sleep_score is None

    def test_source_id_unique_constraint(self, session):
        from sqlalchemy.exc import IntegrityError
        session.add(SleepSession(date=BASE_DATE, source="garmin", source_id="DUPE"))
        session.flush()
        session.add(SleepSession(
            date=BASE_DATE + timedelta(days=1), source="garmin", source_id="DUPE"
        ))
        with pytest.raises(IntegrityError):
            session.flush()

    def test_repr_shows_date_and_score(self, session):
        row = SleepSession(
            date=BASE_DATE, source="garmin", source_id="s001",
            duration_seconds=25200, sleep_score=78,
        )
        session.add(row)
        session.flush()
        r = repr(row)
        assert "2024-06-01" in r
        assert "78" in r
        assert "7.0h" in r


# ---------------------------------------------------------------------------
# upsert_sleep
# ---------------------------------------------------------------------------

class TestUpsertSleep:
    def test_new_night_inserted(self, session):
        night = make_sleep()
        status, row = upsert_sleep(session, night)
        assert status == "inserted"
        assert row.id is not None

    def test_fields_stored_correctly(self, session):
        night = make_sleep(sleep_score=82, avg_spo2=97.1, duration_seconds=27000)
        _, row = upsert_sleep(session, night)
        assert row.sleep_score == 82
        assert row.avg_spo2 == pytest.approx(97.1)
        assert row.duration_seconds == 27000

    def test_same_date_and_source_not_duplicated(self, session):
        night = make_sleep()
        upsert_sleep(session, night)
        session.flush()
        status, _ = upsert_sleep(session, night)
        assert session.query(SleepSession).count() == 1
        assert status in ("updated", "skipped")

    def test_unchanged_night_skipped(self, session):
        night = make_sleep()
        upsert_sleep(session, night)
        session.flush()
        status, _ = upsert_sleep(session, night)
        assert status == "skipped"

    def test_updated_score_triggers_update(self, session):
        night = make_sleep(sleep_score=72)
        upsert_sleep(session, night)
        session.flush()
        # Garmin sometimes finalises scores later
        updated_night = dict(night, sleep_score=78)
        status, row = upsert_sleep(session, updated_night)
        assert status == "updated"
        assert row.sleep_score == 78

    def test_different_dates_both_inserted(self, session):
        night1 = make_sleep(date_dt=BASE_DATE, source_id="g-sleep-01")
        night2 = make_sleep(
            date_dt=BASE_DATE + timedelta(days=1), source_id="g-sleep-02"
        )
        upsert_sleep(session, night1)
        session.flush()
        upsert_sleep(session, night2)
        session.flush()
        assert session.query(SleepSession).count() == 2

    def test_sleep_start_and_end_stored(self, session):
        night = make_sleep()
        _, row = upsert_sleep(session, night)
        assert row.sleep_start is not None
        assert row.sleep_end is not None
        assert row.sleep_end > row.sleep_start

    def test_all_stage_durations_stored(self, session):
        night = make_sleep(
            deep_sleep_seconds=5400,
            light_sleep_seconds=12600,
            rem_sleep_seconds=7200,
            awake_seconds=600,
        )
        _, row = upsert_sleep(session, night)
        assert row.deep_sleep_seconds == 5400
        assert row.light_sleep_seconds == 12600
        assert row.rem_sleep_seconds == 7200
        assert row.awake_seconds == 600

    def test_spo2_and_respiration_stored(self, session):
        night = make_sleep(avg_spo2=96.5, min_spo2=93.0, avg_respiration_rate=14.8)
        _, row = upsert_sleep(session, night)
        assert row.avg_spo2 == pytest.approx(96.5)
        assert row.min_spo2 == pytest.approx(93.0)
        assert row.avg_respiration_rate == pytest.approx(14.8)


# ---------------------------------------------------------------------------
# sync_sleep
# ---------------------------------------------------------------------------

class TestSyncSleep:
    def test_counts_all_new(self, session):
        nights = [
            make_sleep(
                date_dt=BASE_DATE + timedelta(days=i),
                source_id=f"g-sleep-{i:03d}",
            )
            for i in range(5)
        ]
        counts = sync_sleep(session, nights)
        assert counts["inserted"] == 5
        assert counts["updated"] == 0
        assert counts["skipped"] == 0

    def test_idempotent_on_second_run(self, session):
        nights = [make_sleep(source_id="g-sleep-001")]
        sync_sleep(session, nights)
        counts = sync_sleep(session, nights)
        assert counts["skipped"] == 1
        assert counts["inserted"] == 0

    def test_updated_count_when_score_changes(self, session):
        night = make_sleep(source_id="g-sleep-001", sleep_score=70)
        sync_sleep(session, [night])
        night_updated = dict(night, sleep_score=78)
        counts = sync_sleep(session, [night_updated])
        assert counts["updated"] == 1

    def test_empty_list_no_crash(self, session):
        counts = sync_sleep(session, [])
        assert counts == {"inserted": 0, "updated": 0, "skipped": 0}


# ---------------------------------------------------------------------------
# fetch_sleep (Garmin connector) with mocked client
# ---------------------------------------------------------------------------

class TestFetchSleep:
    @patch("connectors.garmin._get_client")
    def test_returns_one_night_per_date(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_sleep_data.return_value = _make_garmin_sleep_response("2024-06-01")
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        results = fetch_sleep(days_back=1)
        assert len(results) == 1

    @patch("connectors.garmin._get_client")
    def test_fields_normalised_correctly(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_sleep_data.return_value = _make_garmin_sleep_response("2024-06-01")
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        night = fetch_sleep(days_back=1)[0]

        assert night["source"] == "garmin"
        assert night["duration_seconds"] == 25200
        assert night["deep_sleep_seconds"] == 5400
        assert night["sleep_score"] == 78
        assert night["sleep_score_qualifier"] == "GOOD"
        assert night["avg_spo2"] == pytest.approx(96.5)
        assert night["avg_respiration_rate"] == pytest.approx(15.2)

    @patch("connectors.garmin._get_client")
    def test_source_id_derived_from_garmin_id(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_sleep_data.return_value = _make_garmin_sleep_response("2024-06-01")
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        night = fetch_sleep(days_back=1)[0]
        assert night["source_id"] == "987654321"

    @patch("connectors.garmin._get_client")
    def test_night_with_no_data_skipped(self, mock_get_client):
        mock_client = MagicMock()
        # Garmin returns an empty response when no sleep was recorded (watch not worn)
        mock_client.get_sleep_data.return_value = {"dailySleepDTO": None}
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        results = fetch_sleep(days_back=3)
        assert results == []

    @patch("connectors.garmin._get_client")
    def test_api_error_per_date_skipped_gracefully(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_sleep_data.side_effect = Exception("timeout")
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        results = fetch_sleep(days_back=3)
        assert results == []

    @patch("connectors.garmin._get_client")
    def test_sleep_start_and_end_are_datetime(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_sleep_data.return_value = _make_garmin_sleep_response("2024-06-01")
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        night = fetch_sleep(days_back=1)[0]
        assert isinstance(night["sleep_start"], datetime)
        assert isinstance(night["sleep_end"], datetime)
        assert night["sleep_end"] > night["sleep_start"]

    @patch("connectors.garmin._get_client")
    def test_days_back_controls_api_call_count(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_sleep_data.return_value = _make_garmin_sleep_response()
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        fetch_sleep(days_back=7)
        assert mock_client.get_sleep_data.call_count == 7

    @patch("connectors.garmin._get_client")
    def test_missing_spo2_handled_gracefully(self, mock_get_client):
        response = _make_garmin_sleep_response("2024-06-01")
        del response["dailySleepDTO"]["averageSpO2Value"]
        mock_client = MagicMock()
        mock_client.get_sleep_data.return_value = response
        mock_get_client.return_value = mock_client

        from connectors.garmin import fetch_sleep
        night = fetch_sleep(days_back=1)[0]
        assert night["avg_spo2"] is None
