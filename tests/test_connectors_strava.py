"""
Tests for connectors/strava.py — sport mapping, normalization, and
lap/stream fetching via mocked stravalib client.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from connectors.strava import (
    _map_sport,
    _safe_float,
    _safe_int,
    _to_naive_utc,
    fetch,
    fetch_laps,
    fetch_streams,
)


# ---------------------------------------------------------------------------
# _map_sport
# ---------------------------------------------------------------------------

class TestMapSport:
    @pytest.mark.parametrize("strava_type,expected", [
        ("Run", "run"),
        ("TrailRun", "run"),
        ("VirtualRun", "run"),
        ("Ride", "ride"),
        ("VirtualRide", "ride"),
        ("MountainBikeRide", "ride"),
        ("GravelRide", "ride"),
        ("EBikeRide", "ride"),
        ("Walk", "walk"),
        ("Hike", "walk"),
        ("Swim", "swim"),
        ("WeightTraining", "strength"),
        ("Yoga", "yoga"),
        ("Elliptical", "cardio"),
        ("Rowing", "cardio"),
        ("Workout", "cardio"),
        ("Crossfit", "cardio"),
        ("UnknownFutureSport", "other"),  # graceful fallback
    ])
    def test_sport_mapping(self, strava_type, expected):
        assert _map_sport(strava_type) == expected


# ---------------------------------------------------------------------------
# _to_naive_utc
# ---------------------------------------------------------------------------

class TestToNaiveUtc:
    def test_aware_datetime_converted(self):
        aware = datetime(2024, 6, 1, 8, 0, 0, tzinfo=timezone.utc)
        result = _to_naive_utc(aware)
        assert result.tzinfo is None
        assert result == datetime(2024, 6, 1, 8, 0, 0)

    def test_naive_datetime_returned_as_is(self):
        naive = datetime(2024, 6, 1, 8, 0, 0)
        result = _to_naive_utc(naive)
        assert result == naive

    def test_none_returns_none(self):
        assert _to_naive_utc(None) is None


# ---------------------------------------------------------------------------
# fetch — normalization with mocked stravalib client
# ---------------------------------------------------------------------------

def _make_strava_activity(
    id=111,
    name="Morning Run",
    sport_type="Run",
    start_date=None,
    elapsed_seconds=3600,
    distance=10050.0,
    elevation=48.0,
    avg_hr=145.0,
    max_hr=172.0,
    avg_watts=None,
    avg_cadence=85.0,
    calories=620,
    avg_speed=2.79,
):
    if start_date is None:
        start_date = datetime(2024, 6, 1, 8, 0, 0, tzinfo=timezone.utc)
    a = MagicMock()
    a.id = id
    a.name = name
    a.sport_type = sport_type
    a.type = sport_type
    a.start_date = start_date
    a.elapsed_time = timedelta(seconds=elapsed_seconds)
    a.distance = distance
    a.total_elevation_gain = elevation
    a.average_heartrate = avg_hr
    a.max_heartrate = max_hr
    a.average_watts = avg_watts
    a.average_cadence = avg_cadence
    a.calories = calories
    a.average_speed = avg_speed
    return a


class TestFetch:
    @patch("connectors.strava._get_client")
    def test_returns_normalized_activities(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [_make_strava_activity()]
        mock_get_client.return_value = mock_client
        results = fetch(limit=10)
        assert len(results) == 1

    @patch("connectors.strava._get_client")
    def test_source_and_id_correct(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [_make_strava_activity(id=999)]
        mock_get_client.return_value = mock_client
        result = fetch()[0]
        assert result.source == "strava"
        assert result.source_id == "999"

    @patch("connectors.strava._get_client")
    def test_sport_type_normalized(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [_make_strava_activity(sport_type="Run")]
        mock_get_client.return_value = mock_client
        result = fetch()[0]
        assert result.sport_type == "run"

    @patch("connectors.strava._get_client")
    def test_start_time_is_naive_utc(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [_make_strava_activity()]
        mock_get_client.return_value = mock_client
        result = fetch()[0]
        assert result.start_time.tzinfo is None
        assert result.start_time == datetime(2024, 6, 1, 8, 0, 0)

    @patch("connectors.strava._get_client")
    def test_limit_cuts_results(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [
            _make_strava_activity(id=i) for i in range(20)
        ]
        mock_get_client.return_value = mock_client
        results = fetch(limit=5)
        assert len(results) == 5

    @patch("connectors.strava._get_client")
    def test_activity_without_start_date_skipped(self, mock_get_client):
        bad = _make_strava_activity()
        bad.start_date = None
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [bad]
        mock_get_client.return_value = mock_client
        results = fetch()
        assert len(results) == 0

    @patch("connectors.strava._get_client")
    def test_none_optional_fields_handled(self, mock_get_client):
        a = _make_strava_activity(avg_hr=None, max_hr=None, avg_watts=None,
                                  avg_cadence=None, calories=None, distance=None)
        mock_client = MagicMock()
        mock_client.get_activities.return_value = [a]
        mock_get_client.return_value = mock_client
        result = fetch()[0]
        assert result.avg_heart_rate is None
        assert result.distance_m is None


# ---------------------------------------------------------------------------
# fetch_laps
# ---------------------------------------------------------------------------

def _make_strava_lap(i=0):
    lap = MagicMock()
    lap.lap_index = i + 1  # Strava is 1-based
    lap.start_date = datetime(2024, 6, 1, 8, i * 6, 0, tzinfo=timezone.utc)
    lap.elapsed_time = timedelta(seconds=360)
    lap.distance = 1000.0
    lap.average_heartrate = 148.0
    lap.max_heartrate = 162.0
    lap.average_speed = 2.78
    lap.max_speed = 3.1
    lap.average_cadence = 85.0
    lap.average_watts = None
    lap.total_elevation_gain = 5.0
    lap.calories = 60
    return lap


class TestFetchLaps:
    @patch("connectors.strava._get_client")
    def test_returns_correct_number_of_laps(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_laps.return_value = [_make_strava_lap(i) for i in range(3)]
        mock_get_client.return_value = mock_client
        laps = fetch_laps("111")
        assert len(laps) == 3

    @patch("connectors.strava._get_client")
    def test_lap_index_converted_to_zero_based(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_laps.return_value = [_make_strava_lap(0)]
        mock_get_client.return_value = mock_client
        lap = fetch_laps("111")[0]
        assert lap["lap_index"] == 0  # converted from Strava's 1-based

    @patch("connectors.strava._get_client")
    def test_lap_distance_and_hr(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_laps.return_value = [_make_strava_lap(0)]
        mock_get_client.return_value = mock_client
        lap = fetch_laps("111")[0]
        assert lap["distance_m"] == 1000.0
        assert lap["avg_heart_rate"] == 148

    @patch("connectors.strava._get_client")
    def test_api_error_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_laps.side_effect = Exception("rate limited")
        mock_get_client.return_value = mock_client
        laps = fetch_laps("111")
        assert laps == []


# ---------------------------------------------------------------------------
# fetch_streams
# ---------------------------------------------------------------------------

def _make_strava_streams(n=5):
    """Return a mock streams dict as stravalib would return it."""
    times = list(range(0, n * 60, 60))
    hrs = [145 + i for i in range(n)]
    speeds = [2.78] * n
    cadences = [85] * n
    alts = [100.0 + i for i in range(n)]
    latlngs = [[52.370 + i * 0.0001, 4.895 + i * 0.0001] for i in range(n)]
    distances = [float(t * 2.78) for t in times]
    grades = [0.5] * n

    def make_stream(data):
        s = MagicMock()
        s.data = data
        return s

    return {
        "time": make_stream(times),
        "heartrate": make_stream(hrs),
        "velocity_smooth": make_stream(speeds),
        "cadence": make_stream(cadences),
        "altitude": make_stream(alts),
        "latlng": make_stream(latlngs),
        "distance": make_stream(distances),
        "grade_smooth": make_stream(grades),
        "watts": None,
    }


class TestFetchStreams:
    @patch("connectors.strava._get_client")
    def test_returns_correct_number_of_points(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_streams.return_value = _make_strava_streams(5)
        mock_get_client.return_value = mock_client
        streams = fetch_streams("111")
        assert len(streams) == 5

    @patch("connectors.strava._get_client")
    def test_time_offset_correct(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_streams.return_value = _make_strava_streams(3)
        mock_get_client.return_value = mock_client
        streams = fetch_streams("111")
        assert streams[0]["time_offset_s"] == 0
        assert streams[1]["time_offset_s"] == 60
        assert streams[2]["time_offset_s"] == 120

    @patch("connectors.strava._get_client")
    def test_heart_rate_and_speed_present(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_streams.return_value = _make_strava_streams(1)
        mock_get_client.return_value = mock_client
        point = fetch_streams("111")[0]
        assert point["heart_rate"] == 145
        assert point["speed_ms"] == pytest.approx(2.78)

    @patch("connectors.strava._get_client")
    def test_latlng_split_into_lat_lng(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_streams.return_value = _make_strava_streams(1)
        mock_get_client.return_value = mock_client
        point = fetch_streams("111")[0]
        assert point["lat"] == pytest.approx(52.370)
        assert point["lng"] == pytest.approx(4.895)

    @patch("connectors.strava._get_client")
    def test_api_error_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_streams.side_effect = Exception("not found")
        mock_get_client.return_value = mock_client
        streams = fetch_streams("111")
        assert streams == []

    @patch("connectors.strava._get_client")
    def test_none_response_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_streams.return_value = None
        mock_get_client.return_value = mock_client
        streams = fetch_streams("111")
        assert streams == []
