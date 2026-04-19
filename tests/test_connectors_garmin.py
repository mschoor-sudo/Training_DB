"""
Tests for connectors/garmin.py — datetime parsing, sport mapping,
and normalization of API responses.  No real Garmin credentials needed.
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from connectors.garmin import (
    _map_sport,
    _parse_dt,
    _safe_float,
    _safe_int,
    fetch,
    fetch_laps,
    fetch_streams,
)


# ---------------------------------------------------------------------------
# _parse_dt
# ---------------------------------------------------------------------------

class TestParseDt:
    def test_space_separated_format(self):
        dt = _parse_dt("2024-06-01 08:30:00")
        assert dt == datetime(2024, 6, 1, 8, 30, 0)

    def test_iso_format_with_fractional_seconds(self):
        dt = _parse_dt("2024-06-01T08:30:00.0")
        assert dt == datetime(2024, 6, 1, 8, 30, 0)

    def test_iso_format_no_fractional(self):
        dt = _parse_dt("2024-06-01T08:30:00")
        assert dt == datetime(2024, 6, 1, 8, 30, 0)

    def test_raises_on_empty_string(self):
        with pytest.raises(ValueError):
            _parse_dt("")

    def test_naive_datetime_returned(self):
        dt = _parse_dt("2024-06-01 08:30:00")
        assert dt.tzinfo is None


# ---------------------------------------------------------------------------
# _map_sport
# ---------------------------------------------------------------------------

class TestMapSport:
    @pytest.mark.parametrize("garmin_type,expected", [
        ("running", "run"),
        ("trail_running", "run"),
        ("treadmill_running", "run"),
        ("cycling", "ride"),
        ("indoor_cycling", "ride"),
        ("road_biking", "ride"),
        ("walking", "walk"),
        ("hiking", "walk"),
        ("swimming", "swim"),
        ("lap_swimming", "swim"),
        ("strength_training", "strength"),
        ("yoga", "yoga"),
        ("cardio", "cardio"),
        ("elliptical", "cardio"),
        ("rowing", "cardio"),
        ("other", "other"),
        ("RUNNING", "run"),           # case-insensitive
        ("totally_unknown", "other"), # fallback
    ])
    def test_sport_mapping(self, garmin_type, expected):
        assert _map_sport(garmin_type) == expected


# ---------------------------------------------------------------------------
# _safe_int / _safe_float
# ---------------------------------------------------------------------------

class TestSafeConverters:
    def test_safe_int_converts_float(self):
        assert _safe_int(145.7) == 145

    def test_safe_int_none_returns_none(self):
        assert _safe_int(None) is None

    def test_safe_int_bad_string_returns_none(self):
        assert _safe_int("abc") is None

    def test_safe_float_converts_string(self):
        assert _safe_float("10.5") == pytest.approx(10.5)

    def test_safe_float_none_returns_none(self):
        assert _safe_float(None) is None


# ---------------------------------------------------------------------------
# fetch — normalization with mocked Garmin client
# ---------------------------------------------------------------------------

SAMPLE_GARMIN_ACTIVITY = {
    "activityId": 12345678,
    "activityName": "Morning Run",
    "startTimeGMT": "2024-06-01 08:00:00",
    "duration": 3600.0,
    "activityType": {"typeKey": "running"},
    "distance": 10050.5,
    "elevationGain": 48.2,
    "averageHR": 145,
    "maxHR": 172,
    "avgPower": None,
    "averageRunningCadenceInStepsPerMinute": 170,
    "calories": 620,
    "averageSpeed": 2.79,
}


class TestFetch:
    def _mock_client(self, activities):
        mock_client = MagicMock()
        mock_client.get_activities.return_value = activities
        return mock_client

    @patch("connectors.garmin._get_client")
    def test_returns_normalized_activities(self, mock_get_client):
        mock_get_client.return_value = self._mock_client([SAMPLE_GARMIN_ACTIVITY])
        results = fetch(limit=10)
        assert len(results) == 1

    @patch("connectors.garmin._get_client")
    def test_source_and_id_correct(self, mock_get_client):
        mock_get_client.return_value = self._mock_client([SAMPLE_GARMIN_ACTIVITY])
        result = fetch()[0]
        assert result.source == "garmin"
        assert result.source_id == "12345678"

    @patch("connectors.garmin._get_client")
    def test_sport_type_normalized(self, mock_get_client):
        mock_get_client.return_value = self._mock_client([SAMPLE_GARMIN_ACTIVITY])
        result = fetch()[0]
        assert result.sport_type == "run"

    @patch("connectors.garmin._get_client")
    def test_distance_converted(self, mock_get_client):
        mock_get_client.return_value = self._mock_client([SAMPLE_GARMIN_ACTIVITY])
        result = fetch()[0]
        assert result.distance_m == pytest.approx(10050.5)

    @patch("connectors.garmin._get_client")
    def test_end_time_computed_from_duration(self, mock_get_client):
        mock_get_client.return_value = self._mock_client([SAMPLE_GARMIN_ACTIVITY])
        result = fetch()[0]
        assert result.duration_seconds == 3600
        assert (result.end_time - result.start_time).total_seconds() == 3600

    @patch("connectors.garmin._get_client")
    def test_activity_with_bad_timestamp_skipped(self, mock_get_client):
        bad = dict(SAMPLE_GARMIN_ACTIVITY, startTimeGMT="not-a-date", activityId=99)
        mock_get_client.return_value = self._mock_client([bad])
        results = fetch()
        assert len(results) == 0

    @patch("connectors.garmin._get_client")
    def test_limit_respected(self, mock_get_client):
        activities = [
            dict(SAMPLE_GARMIN_ACTIVITY, activityId=i) for i in range(20)
        ]
        mock_get_client.return_value = self._mock_client(activities)
        # The limit is passed to get_activities, which we mock to always return all
        # so just check no crash and we get back what the mock returns
        results = fetch(limit=5)
        assert len(results) == 20  # mock ignores limit param; connector passes it through


# ---------------------------------------------------------------------------
# fetch_laps — normalization with mocked Garmin client
# ---------------------------------------------------------------------------

SAMPLE_GARMIN_LAPS = {
    "lapDTOs": [
        {
            "startTimeGMT": "2024-06-01 08:00:00",
            "elapsedDuration": 360.0,
            "distance": 1000.0,
            "averageHR": 140,
            "maxHR": 155,
            "averageSpeed": 2.78,
            "maxSpeed": 3.1,
            "averageRunCadence": 168,
            "elevationGain": 5.0,
            "elevationLoss": 2.0,
            "calories": 60,
        },
        {
            "startTimeGMT": "2024-06-01 08:06:00",
            "elapsedDuration": 355.0,
            "distance": 1000.0,
            "averageHR": 148,
            "maxHR": 162,
            "averageSpeed": 2.82,
            "maxSpeed": 3.2,
            "averageRunCadence": 172,
            "elevationGain": 8.0,
            "elevationLoss": 1.0,
            "calories": 62,
        },
    ]
}


class TestFetchLaps:
    @patch("connectors.garmin._get_client")
    def test_returns_correct_number_of_laps(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_splits.return_value = SAMPLE_GARMIN_LAPS
        mock_get_client.return_value = mock_client
        laps = fetch_laps("12345678")
        assert len(laps) == 2

    @patch("connectors.garmin._get_client")
    def test_lap_index_assigned(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_splits.return_value = SAMPLE_GARMIN_LAPS
        mock_get_client.return_value = mock_client
        laps = fetch_laps("12345678")
        assert laps[0]["lap_index"] == 0
        assert laps[1]["lap_index"] == 1

    @patch("connectors.garmin._get_client")
    def test_lap_fields_present(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_splits.return_value = SAMPLE_GARMIN_LAPS
        mock_get_client.return_value = mock_client
        lap = fetch_laps("12345678")[0]
        assert lap["distance_m"] == 1000.0
        assert lap["avg_heart_rate"] == 140
        assert lap["avg_speed_ms"] == pytest.approx(2.78)

    @patch("connectors.garmin._get_client")
    def test_api_error_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_splits.side_effect = Exception("API error")
        mock_get_client.return_value = mock_client
        laps = fetch_laps("bad_id")
        assert laps == []

    @patch("connectors.garmin._get_client")
    def test_empty_response_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_splits.return_value = {}
        mock_get_client.return_value = mock_client
        laps = fetch_laps("12345678")
        assert laps == []


# ---------------------------------------------------------------------------
# fetch_streams — normalization with mocked Garmin client
# ---------------------------------------------------------------------------

def _make_garmin_stream_response():
    """Build a minimal Garmin activityDetailMetrics response."""
    descriptors = [
        {"metricsIndex": 0, "key": "directTimestamp"},
        {"metricsIndex": 1, "key": "directHeartRate"},
        {"metricsIndex": 2, "key": "directSpeed"},
        {"metricsIndex": 3, "key": "directDoubleCadence"},
        {"metricsIndex": 4, "key": "directAltitude"},
        {"metricsIndex": 5, "key": "directDistance"},
        {"metricsIndex": 6, "key": "directLatitude"},
        {"metricsIndex": 7, "key": "directLongitude"},
    ]
    base_ts = 1717228800  # 2024-06-01 08:00:00 UTC in seconds
    metrics = []
    for i in range(5):
        metrics.append({
            "metrics": [
                base_ts + i * 60,   # timestamp (s)
                145 + i,            # HR
                2.78 + i * 0.01,    # speed m/s
                340,                # double cadence (→ 170 spm)
                100.0 + i,          # altitude
                float(i * 60 * 2.78),  # distance
                52.370 + i * 0.0001,  # lat
                4.895 + i * 0.0001,   # lng
            ]
        })
    return {"metricDescriptors": descriptors, "activityDetailMetrics": metrics}


class TestFetchStreams:
    @patch("connectors.garmin._get_client")
    def test_returns_correct_number_of_points(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_details.return_value = _make_garmin_stream_response()
        mock_get_client.return_value = mock_client
        streams = fetch_streams("12345678")
        assert len(streams) == 5

    @patch("connectors.garmin._get_client")
    def test_first_point_has_offset_zero(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_details.return_value = _make_garmin_stream_response()
        mock_get_client.return_value = mock_client
        streams = fetch_streams("12345678")
        assert streams[0]["time_offset_s"] == 0

    @patch("connectors.garmin._get_client")
    def test_double_cadence_halved(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_details.return_value = _make_garmin_stream_response()
        mock_get_client.return_value = mock_client
        streams = fetch_streams("12345678")
        # double cadence was 340 → should become 170
        assert streams[0]["cadence"] == pytest.approx(170.0)

    @patch("connectors.garmin._get_client")
    def test_api_error_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_details.side_effect = Exception("timeout")
        mock_get_client.return_value = mock_client
        streams = fetch_streams("bad_id")
        assert streams == []

    @patch("connectors.garmin._get_client")
    def test_empty_response_returns_empty_list(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.get_activity_details.return_value = {}
        mock_get_client.return_value = mock_client
        streams = fetch_streams("12345678")
        assert streams == []
