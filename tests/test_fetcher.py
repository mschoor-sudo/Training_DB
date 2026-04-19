"""
Tests for sync/fetcher.py — orchestration and routing logic.
"""

from unittest.mock import patch

import pytest

from sync.fetcher import fetch_all, fetch_laps_for_activity, fetch_streams_for_activity
from tests.conftest import make_activity, make_lap, make_stream_point


# ---------------------------------------------------------------------------
# fetch_all orchestration
# ---------------------------------------------------------------------------

class TestFetchAll:
    def _make_activities(self, source, n=2):
        return [
            make_activity(source=source, source_id=f"{source[0]}{i:03d}", start_offset_minutes=i * 60)
            for i in range(n)
        ]

    def test_returns_combined_list(self):
        garmin_acts = self._make_activities("garmin", 3)
        strava_acts = self._make_activities("strava", 2)
        peloton_acts = self._make_activities("peloton", 1)

        with patch("connectors.garmin.fetch", return_value=garmin_acts), \
             patch("connectors.strava.fetch", return_value=strava_acts), \
             patch("connectors.peloton.fetch", return_value=peloton_acts):
            from sync.fetcher import fetch_all as real_fetch_all
            results = real_fetch_all(peloton=True, garmin=True, strava=True, limit=10)

        assert len(results) == 6

    def test_sorted_oldest_first(self):
        acts = [
            make_activity(source="garmin", source_id="g001", start_offset_minutes=60),
            make_activity(source="strava", source_id="s001", start_offset_minutes=0),
            make_activity(source="peloton", source_id="p001", start_offset_minutes=120),
        ]
        with patch("connectors.garmin.fetch", return_value=[acts[0]]), \
             patch("connectors.strava.fetch", return_value=[acts[1]]), \
             patch("connectors.peloton.fetch", return_value=[acts[2]]):
            from sync.fetcher import fetch_all as real_fetch_all
            results = real_fetch_all(peloton=True, garmin=True, strava=True)

        for i in range(len(results) - 1):
            assert results[i].start_time <= results[i + 1].start_time

    def test_connector_error_does_not_crash(self):
        with patch("connectors.garmin.fetch", side_effect=Exception("auth failed")), \
             patch("connectors.strava.fetch", return_value=[make_activity(source="strava", source_id="s1")]), \
             patch("connectors.peloton.fetch", return_value=[]):
            from sync.fetcher import fetch_all as real_fetch_all
            results = real_fetch_all(garmin=True, strava=True, peloton=False)

        # Garmin failed but Strava results still returned
        assert len(results) == 1
        assert results[0].source == "strava"

    def test_only_requested_sources_called(self):
        with patch("connectors.garmin.fetch", return_value=[]) as garmin_mock, \
             patch("connectors.strava.fetch", return_value=[]) as strava_mock, \
             patch("connectors.peloton.fetch", return_value=[]) as peloton_mock:
            from sync.fetcher import fetch_all as real_fetch_all
            real_fetch_all(peloton=False, garmin=True, strava=False)

        garmin_mock.assert_called_once()
        strava_mock.assert_not_called()
        peloton_mock.assert_not_called()


# ---------------------------------------------------------------------------
# fetch_laps_for_activity routing
# ---------------------------------------------------------------------------

class TestFetchLapsForActivity:
    def test_routes_garmin_to_garmin_connector(self):
        with patch("connectors.garmin.fetch_laps", return_value=[make_lap()]) as mock_fn:
            result = fetch_laps_for_activity("garmin", "g001")
        mock_fn.assert_called_once_with("g001")
        assert len(result) == 1

    def test_routes_strava_to_strava_connector(self):
        with patch("connectors.strava.fetch_laps", return_value=[make_lap()]) as mock_fn:
            result = fetch_laps_for_activity("strava", "s001")
        mock_fn.assert_called_once_with("s001")
        assert len(result) == 1

    def test_peloton_returns_empty_list(self):
        result = fetch_laps_for_activity("peloton", "p001")
        assert result == []

    def test_unknown_source_returns_empty_list(self):
        result = fetch_laps_for_activity("unknown", "x001")
        assert result == []


# ---------------------------------------------------------------------------
# fetch_streams_for_activity routing
# ---------------------------------------------------------------------------

class TestFetchStreamsForActivity:
    def test_routes_garmin_to_garmin_connector(self):
        mock_pts = [make_stream_point(t) for t in range(0, 60, 10)]
        with patch("connectors.garmin.fetch_streams", return_value=mock_pts) as mock_fn:
            result = fetch_streams_for_activity("garmin", "g001")
        mock_fn.assert_called_once_with("g001")
        assert len(result) == 6

    def test_routes_strava_to_strava_connector(self):
        mock_pts = [make_stream_point(0)]
        with patch("connectors.strava.fetch_streams", return_value=mock_pts) as mock_fn:
            result = fetch_streams_for_activity("strava", "s001")
        mock_fn.assert_called_once_with("s001")
        assert len(result) == 1

    def test_peloton_returns_empty_list(self):
        result = fetch_streams_for_activity("peloton", "p001")
        assert result == []

    def test_unknown_source_returns_empty_list(self):
        result = fetch_streams_for_activity("mystery_platform", "x001")
        assert result == []
