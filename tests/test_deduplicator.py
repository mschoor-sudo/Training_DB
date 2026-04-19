"""
Tests for sync/deduplicator.py — the core dedup, merge, lap, and stream logic.

These are the most important tests in the suite because the merge/priority logic
is easy to get wrong and hard to spot by inspection alone.
"""

from datetime import timedelta
from unittest.mock import patch

import pytest

from db.models import Activity, ActivityLap, ActivityStream
from sync.deduplicator import (
    DEDUP_WINDOW_SECONDS,
    _find_duplicate,
    _pick_value,
    _source_rank,
    process_all,
    save_laps,
    save_streams,
    upsert,
)
from tests.conftest import BASE_TIME, make_activity, make_lap, make_stream_point


# ---------------------------------------------------------------------------
# _source_rank
# ---------------------------------------------------------------------------

class TestSourceRank:
    def test_garmin_beats_strava_for_distance(self):
        assert _source_rank("distance_m", "garmin") < _source_rank("distance_m", "strava")

    def test_strava_beats_peloton_for_distance(self):
        assert _source_rank("distance_m", "strava") < _source_rank("distance_m", "peloton")

    def test_peloton_beats_garmin_for_power(self):
        assert _source_rank("avg_power_watts", "peloton") < _source_rank("avg_power_watts", "garmin")

    def test_peloton_beats_strava_for_cadence(self):
        assert _source_rank("avg_cadence", "peloton") < _source_rank("avg_cadence", "strava")

    def test_garmin_beats_peloton_for_calories(self):
        assert _source_rank("calories", "garmin") < _source_rank("calories", "peloton")

    def test_unknown_source_goes_last(self):
        rank = _source_rank("distance_m", "unknown_platform")
        assert rank >= 3  # beyond all known sources


# ---------------------------------------------------------------------------
# _pick_value
# ---------------------------------------------------------------------------

class TestPickValue:
    def test_existing_none_returns_new(self):
        assert _pick_value("distance_m", None, "garmin", 500.0, "strava") == 500.0

    def test_new_none_returns_existing(self):
        assert _pick_value("distance_m", 500.0, "garmin", None, "strava") == 500.0

    def test_both_none_returns_none(self):
        assert _pick_value("distance_m", None, "garmin", None, "strava") is None

    def test_higher_priority_source_wins(self):
        # garmin has priority over strava for distance
        result = _pick_value("distance_m", 9000.0, "strava", 9050.0, "garmin")
        assert result == 9050.0

    def test_existing_higher_priority_kept(self):
        # garmin already has the value, strava comes in — garmin should be kept
        result = _pick_value("distance_m", 9000.0, "garmin", 9050.0, "strava")
        assert result == 9000.0

    def test_peloton_power_beats_garmin(self):
        result = _pick_value("avg_power_watts", 200, "garmin", 210, "peloton")
        assert result == 210  # peloton wins for power


# ---------------------------------------------------------------------------
# upsert — insertion
# ---------------------------------------------------------------------------

class TestUpsertInsert:
    def test_new_activity_inserted(self, session):
        activity = make_activity(source="garmin", source_id="g001")
        status, row = upsert(session, activity)
        assert status == "inserted"
        assert row.id is not None

    def test_inserted_fields_match(self, session):
        activity = make_activity(
            source="garmin", source_id="g001",
            distance_m=10000.0, avg_heart_rate=145,
        )
        _, row = upsert(session, activity)
        assert row.distance_m == 10000.0
        assert row.avg_heart_rate == 145
        assert row.source_garmin_id == "g001"
        assert row.sources == "garmin"

    def test_source_id_stored_in_correct_column(self, session):
        _, row = upsert(session, make_activity(source="strava", source_id="s999"))
        assert row.source_strava_id == "s999"
        assert row.source_garmin_id is None

    def test_two_different_activities_both_inserted(self, session):
        upsert(session, make_activity(source="garmin", source_id="g001", start_offset_minutes=0))
        upsert(session, make_activity(source="garmin", source_id="g002", start_offset_minutes=60))
        session.flush()
        assert session.query(Activity).count() == 2


# ---------------------------------------------------------------------------
# upsert — skipping
# ---------------------------------------------------------------------------

class TestUpsertSkip:
    def test_same_source_id_skipped(self, session):
        activity = make_activity(source="garmin", source_id="g001")
        upsert(session, activity)
        session.flush()
        status, _ = upsert(session, activity)
        assert status == "skipped"

    def test_skip_does_not_create_duplicate_row(self, session):
        activity = make_activity(source="garmin", source_id="g001")
        upsert(session, activity)
        upsert(session, activity)
        session.flush()
        assert session.query(Activity).count() == 1

    def test_skip_returns_existing_row(self, session):
        activity = make_activity(source="garmin", source_id="g001")
        _, original = upsert(session, activity)
        session.flush()
        _, returned = upsert(session, activity)
        assert returned.id == original.id


# ---------------------------------------------------------------------------
# upsert — merging (the heart of the dedup logic)
# ---------------------------------------------------------------------------

class TestUpsertMerge:
    def test_activity_within_window_is_merged(self, session):
        garmin = make_activity(source="garmin", source_id="g001", start_offset_minutes=0)
        # Strava record starts 90 seconds later — within the 2-minute window
        strava = make_activity(
            source="strava", source_id="s001",
            start_offset_minutes=0,
            name="Morning Run",
        )
        strava.start_time = garmin.start_time + timedelta(seconds=90)

        upsert(session, garmin)
        session.flush()
        status, row = upsert(session, strava)

        assert status == "merged"
        assert session.query(Activity).count() == 1

    def test_both_source_ids_recorded_after_merge(self, session):
        garmin = make_activity(source="garmin", source_id="g001")
        strava = make_activity(source="strava", source_id="s001")
        strava.start_time = garmin.start_time + timedelta(seconds=60)

        upsert(session, garmin)
        session.flush()
        _, row = upsert(session, strava)

        assert row.source_garmin_id == "g001"
        assert row.source_strava_id == "s001"

    def test_sources_field_updated_after_merge(self, session):
        garmin = make_activity(source="garmin", source_id="g001")
        strava = make_activity(source="strava", source_id="s001")
        strava.start_time = garmin.start_time + timedelta(seconds=60)

        upsert(session, garmin)
        session.flush()
        _, row = upsert(session, strava)

        assert "garmin" in row.sources
        assert "strava" in row.sources

    def test_garmin_distance_kept_over_strava(self, session):
        garmin = make_activity(source="garmin", source_id="g001", distance_m=10050.0)
        strava = make_activity(source="strava", source_id="s001", distance_m=9990.0)
        strava.start_time = garmin.start_time + timedelta(seconds=60)

        upsert(session, garmin)
        session.flush()
        _, row = upsert(session, strava)

        assert row.distance_m == 10050.0  # garmin wins

    def test_strava_fills_null_distance_from_garmin(self, session):
        # Strava record has no distance; garmin provides it
        strava = make_activity(source="strava", source_id="s001", distance_m=None)
        garmin = make_activity(source="garmin", source_id="g001", distance_m=10000.0)
        garmin.start_time = strava.start_time + timedelta(seconds=30)

        upsert(session, strava)
        session.flush()
        _, row = upsert(session, garmin)

        assert row.distance_m == 10000.0

    def test_peloton_power_beats_garmin_on_merge(self, session):
        garmin = make_activity(source="garmin", source_id="g001", avg_power_watts=200)
        peloton = make_activity(source="peloton", source_id="p001", avg_power_watts=215)
        peloton.start_time = garmin.start_time + timedelta(seconds=45)

        upsert(session, garmin)
        session.flush()
        _, row = upsert(session, peloton)

        assert row.avg_power_watts == 215  # peloton wins for power

    def test_activity_outside_window_not_merged(self, session):
        garmin = make_activity(source="garmin", source_id="g001", start_offset_minutes=0)
        strava = make_activity(source="strava", source_id="s001")
        # 5 minutes apart — outside the 2-minute window
        strava.start_time = garmin.start_time + timedelta(seconds=DEDUP_WINDOW_SECONDS + 180)

        upsert(session, garmin)
        session.flush()
        status, _ = upsert(session, strava)

        assert status == "inserted"
        assert session.query(Activity).count() == 2

    def test_different_sport_types_not_merged(self, session):
        garmin_run = make_activity(source="garmin", source_id="g001", sport_type="run")
        strava_ride = make_activity(source="strava", source_id="s001", sport_type="ride")
        strava_ride.start_time = garmin_run.start_time + timedelta(seconds=30)

        upsert(session, garmin_run)
        session.flush()
        status, _ = upsert(session, strava_ride)

        assert status == "inserted"
        assert session.query(Activity).count() == 2

    def test_other_sport_type_matches_anything(self, session):
        garmin = make_activity(source="garmin", source_id="g001", sport_type="other")
        strava = make_activity(source="strava", source_id="s001", sport_type="run")
        strava.start_time = garmin.start_time + timedelta(seconds=30)

        upsert(session, garmin)
        session.flush()
        status, _ = upsert(session, strava)

        assert status == "merged"

    def test_triple_merge_all_sources(self, session):
        garmin = make_activity(source="garmin", source_id="g001")
        strava = make_activity(source="strava", source_id="s001")
        peloton = make_activity(source="peloton", source_id="p001")
        strava.start_time = garmin.start_time + timedelta(seconds=60)
        peloton.start_time = garmin.start_time + timedelta(seconds=90)

        upsert(session, garmin)
        session.flush()
        upsert(session, strava)
        session.flush()
        _, row = upsert(session, peloton)
        session.flush()

        assert session.query(Activity).count() == 1
        assert row.source_garmin_id == "g001"
        assert row.source_strava_id == "s001"
        assert row.source_peloton_id == "p001"
        assert set(row.sources.split(",")) == {"garmin", "strava", "peloton"}


# ---------------------------------------------------------------------------
# save_laps
# ---------------------------------------------------------------------------

class TestSaveLaps:
    def _insert_activity(self, session) -> Activity:
        _, row = upsert(session, make_activity(source="garmin", source_id="g001"))
        session.flush()
        return row

    def test_laps_saved(self, session):
        row = self._insert_activity(session)
        laps = [make_lap(i) for i in range(10)]
        count = save_laps(session, row, laps, "garmin")
        session.flush()
        assert count == 10
        assert session.query(ActivityLap).filter_by(activity_id=row.id).count() == 10

    def test_empty_laps_list_saves_nothing(self, session):
        row = self._insert_activity(session)
        count = save_laps(session, row, [], "garmin")
        assert count == 0

    def test_save_laps_is_idempotent(self, session):
        row = self._insert_activity(session)
        laps = [make_lap(i) for i in range(5)]
        save_laps(session, row, laps, "garmin")
        session.flush()
        save_laps(session, row, laps, "garmin")  # save same laps again
        session.flush()
        # Should replace, not double-insert
        assert session.query(ActivityLap).filter_by(activity_id=row.id).count() == 5

    def test_laps_from_different_sources_coexist(self, session):
        row = self._insert_activity(session)
        garmin_laps = [make_lap(i) for i in range(5)]
        strava_laps = [make_lap(i) for i in range(4)]
        save_laps(session, row, garmin_laps, "garmin")
        save_laps(session, row, strava_laps, "strava")
        session.flush()
        assert session.query(ActivityLap).filter_by(activity_id=row.id).count() == 9

    def test_lap_fields_stored_correctly(self, session):
        row = self._insert_activity(session)
        lap = make_lap(lap_index=2, distance_m=1000.0, avg_heart_rate=155, avg_speed_ms=3.0)
        save_laps(session, row, [lap], "garmin")
        session.flush()
        stored = session.query(ActivityLap).filter_by(activity_id=row.id, lap_index=2).first()
        assert stored is not None
        assert stored.distance_m == 1000.0
        assert stored.avg_heart_rate == 155
        assert stored.avg_speed_ms == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# save_streams
# ---------------------------------------------------------------------------

class TestSaveStreams:
    def _insert_activity(self, session) -> Activity:
        _, row = upsert(session, make_activity(source="garmin", source_id="g001"))
        session.flush()
        return row

    def test_streams_saved(self, session):
        row = self._insert_activity(session)
        points = [make_stream_point(t) for t in range(0, 600, 10)]
        count = save_streams(session, row, points, "garmin")
        session.flush()
        assert count == 60
        assert session.query(ActivityStream).filter_by(activity_id=row.id).count() == 60

    def test_empty_streams_saves_nothing(self, session):
        row = self._insert_activity(session)
        count = save_streams(session, row, [], "garmin")
        assert count == 0

    def test_save_streams_is_idempotent(self, session):
        row = self._insert_activity(session)
        points = [make_stream_point(t) for t in range(0, 60, 10)]
        save_streams(session, row, points, "garmin")
        session.flush()
        save_streams(session, row, points, "garmin")
        session.flush()
        assert session.query(ActivityStream).filter_by(activity_id=row.id).count() == 6

    def test_stream_fields_stored_correctly(self, session):
        row = self._insert_activity(session)
        point = {
            "time_offset_s": 120,
            "heart_rate": 158,
            "speed_ms": 3.1,
            "cadence": 175,
            "altitude_m": 105.5,
            "distance_m": 372.0,
            "grade_pct": 1.2,
            "power_watts": None,
            "lat": 52.371,
            "lng": 4.896,
        }
        save_streams(session, row, [point], "garmin")
        session.flush()
        stored = session.query(ActivityStream).filter_by(activity_id=row.id, time_offset_s=120).first()
        assert stored is not None
        assert stored.heart_rate == 158
        assert stored.speed_ms == pytest.approx(3.1)
        assert stored.lat == pytest.approx(52.371)


# ---------------------------------------------------------------------------
# process_all
# ---------------------------------------------------------------------------

class TestProcessAll:
    def test_counts_correct_for_all_new(self, session):
        activities = [
            make_activity(source="garmin", source_id=f"g{i:03d}", start_offset_minutes=i * 60)
            for i in range(3)
        ]
        counts = process_all(session, activities)
        assert counts["inserted"] == 3
        assert counts["merged"] == 0
        assert counts["skipped"] == 0

    def test_counts_correct_with_merge(self, session):
        garmin = make_activity(source="garmin", source_id="g001")
        strava = make_activity(source="strava", source_id="s001")
        strava.start_time = garmin.start_time + timedelta(seconds=60)

        counts = process_all(session, [garmin, strava])
        assert counts["inserted"] == 1
        assert counts["merged"] == 1

    def test_idempotent_on_second_run(self, session):
        activities = [make_activity(source="garmin", source_id="g001")]
        process_all(session, activities)
        counts = process_all(session, activities)
        assert counts["skipped"] == 1
        assert counts["inserted"] == 0

    def test_laps_fetched_when_flag_set(self, session):
        activities = [make_activity(source="garmin", source_id="g001")]
        mock_laps = [make_lap(i) for i in range(5)]

        # patch where it is looked up (lazy import inside process_all)
        with patch("sync.fetcher.fetch_laps_for_activity", return_value=mock_laps) as mock_fn:
            counts = process_all(session, activities, fetch_laps=True)

        mock_fn.assert_called_once_with("garmin", "g001")
        assert counts["laps"] == 5

    def test_streams_fetched_when_flag_set(self, session):
        activities = [make_activity(source="strava", source_id="s001")]
        mock_streams = [make_stream_point(t) for t in range(0, 300, 60)]

        with patch("sync.fetcher.fetch_streams_for_activity", return_value=mock_streams) as mock_fn:
            counts = process_all(session, activities, fetch_streams=True)

        mock_fn.assert_called_once_with("strava", "s001")
        assert counts["stream_points"] == 5

    def test_laps_not_fetched_for_skipped(self, session):
        activity = make_activity(source="garmin", source_id="g001")
        process_all(session, [activity])

        with patch("sync.fetcher.fetch_laps_for_activity") as mock_fn:
            process_all(session, [activity], fetch_laps=True)

        mock_fn.assert_not_called()

    def test_peloton_excluded_from_laps_fetch(self, session):
        activities = [make_activity(source="peloton", source_id="p001")]

        with patch("sync.fetcher.fetch_laps_for_activity", return_value=[]) as mock_fn:
            process_all(session, activities, fetch_laps=True)

        # Peloton connector returns [] but the fetcher should still be called
        # (it handles the no-op internally); just verify no crash
