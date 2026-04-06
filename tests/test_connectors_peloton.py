"""
Tests for connectors/peloton.py — sport mapping, unit conversion,
and normalization of Peloton API responses.
"""

from unittest.mock import MagicMock, patch

import pytest

from connectors.peloton import _map_sport, _safe_int, fetch


# ---------------------------------------------------------------------------
# _map_sport
# ---------------------------------------------------------------------------

class TestMapSport:
    @pytest.mark.parametrize("discipline,expected", [
        ("Cycling", "ride"),
        ("Running", "run"),
        ("Walking", "walk"),
        ("Strength", "strength"),
        ("Yoga", "yoga"),
        ("Cardio", "cardio"),
        ("Bike Bootcamp", "ride"),
        ("Stretching", "other"),
        ("Meditation", "other"),
        ("Row", "cardio"),
        ("Unknown Discipline", "other"),  # fallback
    ])
    def test_sport_mapping(self, discipline, expected):
        assert _map_sport(discipline) == expected


# ---------------------------------------------------------------------------
# fetch — normalization with mocked pylotoncycle
# ---------------------------------------------------------------------------

SAMPLE_PELOTON_WORKOUT = {
    "id": "peloton-abc123",
    "created_at": 1717228800,    # 2024-06-01 08:00:00 UTC
    "duration": 2700,            # 45 min
    "fitness_discipline_display_name": "Cycling",
    "ride": {"title": "45 Min HIIT Ride"},
    "calories_burned": 420,
    "avg_cadence": 85,
    "avg_heart_rate": 148,
    "max_heart_rate": 172,
    "workout_metrics_details": {},
    "distance": None,            # indoor cycling — no distance
}

SAMPLE_PELOTON_RUN = {
    "id": "peloton-run001",
    "created_at": 1717228800,
    "duration": 1800,
    "fitness_discipline_display_name": "Running",
    "ride": {"title": "30 Min Run"},
    "calories_burned": 310,
    "avg_cadence": 170,
    "avg_heart_rate": 155,
    "max_heart_rate": 180,
    "workout_metrics_details": {},
    "distance": 3.1,             # miles (treadmill)
}


class TestFetch:
    @patch("connectors.peloton.pylotoncycle", create=True)
    def _run_fetch(self, workouts, mock_module):
        mock_client = MagicMock()
        mock_client.GetWorkoutList.return_value = workouts
        mock_module.PylotonCycle.return_value = mock_client
        with patch.dict("os.environ", {"PELOTON_EMAIL": "a@b.com", "PELOTON_PASSWORD": "pw"}):
            with patch("connectors.peloton.pylotoncycle", mock_module):
                return fetch(limit=10)

    def test_cycling_workout_normalized(self):
        import os
        mock_pyloton = MagicMock()
        mock_client = MagicMock()
        mock_client.GetWorkoutList.return_value = [SAMPLE_PELOTON_WORKOUT]
        mock_pyloton.PylotonCycle.return_value = mock_client

        with patch.dict(os.environ, {"PELOTON_EMAIL": "a@b.com", "PELOTON_PASSWORD": "pw"}):
            with patch.dict("sys.modules", {"pylotoncycle": mock_pyloton}):
                results = fetch(limit=10)

        assert len(results) == 1
        result = results[0]
        assert result.source == "peloton"
        assert result.source_id == "peloton-abc123"
        assert result.sport_type == "ride"
        assert result.name == "45 Min HIIT Ride"
        assert result.duration_seconds == 2700
        assert result.calories == 420
        assert result.avg_cadence == 85
        assert result.avg_heart_rate == 148
        assert result.max_heart_rate == 172
        assert result.distance_m is None  # indoor cycling

    def test_treadmill_run_distance_converted_from_miles(self):
        import os
        mock_pyloton = MagicMock()
        mock_client = MagicMock()
        mock_client.GetWorkoutList.return_value = [SAMPLE_PELOTON_RUN]
        mock_pyloton.PylotonCycle.return_value = mock_client

        with patch.dict(os.environ, {"PELOTON_EMAIL": "a@b.com", "PELOTON_PASSWORD": "pw"}):
            with patch.dict("sys.modules", {"pylotoncycle": mock_pyloton}):
                results = fetch(limit=10)

        result = results[0]
        assert result.sport_type == "run"
        # 3.1 miles → metres
        assert result.distance_m == pytest.approx(3.1 * 1609.344, rel=1e-4)

    def test_end_time_is_start_plus_duration(self):
        import os
        mock_pyloton = MagicMock()
        mock_client = MagicMock()
        mock_client.GetWorkoutList.return_value = [SAMPLE_PELOTON_WORKOUT]
        mock_pyloton.PylotonCycle.return_value = mock_client

        with patch.dict(os.environ, {"PELOTON_EMAIL": "a@b.com", "PELOTON_PASSWORD": "pw"}):
            with patch.dict("sys.modules", {"pylotoncycle": mock_pyloton}):
                results = fetch(limit=10)

        result = results[0]
        diff = (result.end_time - result.start_time).total_seconds()
        assert diff == 2700

    def test_missing_pylotoncycle_raises_import_error(self):
        import sys
        with patch.dict(os.environ, {"PELOTON_EMAIL": "a@b.com", "PELOTON_PASSWORD": "pw"}):
            with patch.dict("sys.modules", {"pylotoncycle": None}):
                with pytest.raises(ImportError):
                    fetch()

    def test_safe_int_handles_none(self):
        assert _safe_int(None) is None

    def test_safe_int_handles_float(self):
        assert _safe_int(145.9) == 145


import os  # needed for the test above
