"""
Strava connector using stravalib.

Required env vars:
  STRAVA_CLIENT_ID
  STRAVA_CLIENT_SECRET
  STRAVA_REDIRECT_URI   (default: http://localhost/)

OAuth tokens are cached in strava_token.json next to this file.
On first run you will be prompted to authorise via a browser URL.

Rate limits: 100 requests / 15 min, 1000 / day.
Fetching streams costs 1 request per activity — use --streams sparingly.
"""

import json
import os
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

from connectors.base import (
    SPORT_CARDIO,
    SPORT_OTHER,
    SPORT_RIDE,
    SPORT_RUN,
    SPORT_STRENGTH,
    SPORT_SWIM,
    SPORT_WALK,
    SPORT_YOGA,
    NormalizedActivity,
)

TOKEN_FILE = Path(__file__).parent.parent / "strava_token.json"

_SPORT_MAP = {
    "Run": SPORT_RUN,
    "TrailRun": SPORT_RUN,
    "VirtualRun": SPORT_RUN,
    "Ride": SPORT_RIDE,
    "VirtualRide": SPORT_RIDE,
    "MountainBikeRide": SPORT_RIDE,
    "GravelRide": SPORT_RIDE,
    "EBikeRide": SPORT_RIDE,
    "Walk": SPORT_WALK,
    "Hike": SPORT_WALK,
    "Swim": SPORT_SWIM,
    "WeightTraining": SPORT_STRENGTH,
    "Yoga": SPORT_YOGA,
    "Elliptical": SPORT_CARDIO,
    "Rowing": SPORT_CARDIO,
    "Crossfit": SPORT_CARDIO,
    "Workout": SPORT_CARDIO,
}

_STREAM_TYPES = [
    "time",
    "heartrate",
    "velocity_smooth",
    "cadence",
    "altitude",
    "latlng",
    "watts",
    "distance",
    "grade_smooth",
]


def _map_sport(strava_type: str) -> str:
    return _SPORT_MAP.get(strava_type, SPORT_OTHER)


def _load_tokens() -> dict | None:
    if TOKEN_FILE.exists():
        return json.loads(TOKEN_FILE.read_text())
    return None


def _save_tokens(tokens: dict) -> None:
    TOKEN_FILE.write_text(json.dumps(tokens, indent=2))


def _get_client():
    """Return an authenticated stravalib Client, handling OAuth flow."""
    try:
        from stravalib import Client
    except ImportError:
        raise ImportError("stravalib not installed. Run: pip install stravalib")

    client_id = int(os.environ["STRAVA_CLIENT_ID"])
    client_secret = os.environ["STRAVA_CLIENT_SECRET"]
    redirect_uri = os.getenv("STRAVA_REDIRECT_URI", "http://localhost/")

    client = Client()
    tokens = _load_tokens()

    if tokens:
        from time import time
        if tokens.get("expires_at", 0) < time():
            refreshed = client.refresh_access_token(
                client_id=client_id,
                client_secret=client_secret,
                refresh_token=tokens["refresh_token"],
            )
            tokens = {
                "access_token": refreshed["access_token"],
                "refresh_token": refreshed["refresh_token"],
                "expires_at": refreshed["expires_at"],
            }
            _save_tokens(tokens)
        client.access_token = tokens["access_token"]
    else:
        auth_url = client.authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            scope=["read", "activity:read_all"],
        )
        print("\n--- Strava OAuth Setup ---")
        print("Open this URL in your browser to authorise:")
        print(f"\n  {auth_url}\n")
        try:
            webbrowser.open(auth_url)
        except Exception:
            pass
        redirect_response = input("Paste the full redirect URL here: ").strip()

        from urllib.parse import parse_qs, urlparse
        code = parse_qs(urlparse(redirect_response).query).get("code", [None])[0]
        if not code:
            raise ValueError("Could not extract code from redirect URL")

        token_response = client.exchange_code_for_token(
            client_id=client_id, client_secret=client_secret, code=code
        )
        tokens = {
            "access_token": token_response["access_token"],
            "refresh_token": token_response["refresh_token"],
            "expires_at": token_response["expires_at"],
        }
        _save_tokens(tokens)
        client.access_token = tokens["access_token"]
        print("Strava tokens saved to strava_token.json\n")

    return client


def _to_naive_utc(dt) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(None).replace(tzinfo=None)
    return dt


def fetch(limit: int = 100) -> list[NormalizedActivity]:
    """Fetch up to `limit` activities from Strava."""
    client = _get_client()

    activities: list[NormalizedActivity] = []
    count = 0
    for a in client.get_activities():
        if count >= limit:
            break
        count += 1

        activity_id = str(a.id)
        start = _to_naive_utc(a.start_date)
        if start is None:
            continue

        duration = int(a.elapsed_time.total_seconds()) if a.elapsed_time else 0
        end = start + timedelta(seconds=duration)

        sport_type_str = str(a.sport_type or a.type or "")
        sport = _map_sport(sport_type_str)
        name = a.name or sport.title()

        activities.append(
            NormalizedActivity(
                start_time=start,
                end_time=end,
                duration_seconds=duration,
                sport_type=sport,
                name=name,
                source="strava",
                source_id=activity_id,
                distance_m=float(a.distance) if a.distance else None,
                elevation_gain_m=float(a.total_elevation_gain) if a.total_elevation_gain else None,
                avg_heart_rate=int(a.average_heartrate) if a.average_heartrate else None,
                max_heart_rate=int(a.max_heartrate) if a.max_heartrate else None,
                avg_power_watts=int(a.average_watts) if a.average_watts else None,
                avg_cadence=int(a.average_cadence) if a.average_cadence else None,
                calories=int(a.calories) if a.calories else None,
                avg_speed_ms=float(a.average_speed) if a.average_speed else None,
            )
        )

    return activities


def fetch_laps(strava_activity_id: str) -> list[dict]:
    """
    Fetch lap data for a single Strava activity.

    Strava splits laps based on the athlete's lap button presses or
    auto-lap settings (typically every 1 km).
    """
    client = _get_client()

    try:
        laps = client.get_activity_laps(int(strava_activity_id))
    except Exception as e:
        print(f"    [strava] Could not fetch laps for {strava_activity_id}: {e}")
        return []

    result = []
    for lap in laps:
        start = _to_naive_utc(lap.start_date)
        result.append({
            "lap_index": (lap.lap_index - 1) if lap.lap_index else 0,  # Strava is 1-based
            "start_time": start,
            "duration_seconds": float(lap.elapsed_time.total_seconds()) if lap.elapsed_time else None,
            "distance_m": float(lap.distance) if lap.distance else None,
            "avg_heart_rate": int(lap.average_heartrate) if lap.average_heartrate else None,
            "max_heart_rate": int(lap.max_heartrate) if lap.max_heartrate else None,
            "avg_speed_ms": float(lap.average_speed) if lap.average_speed else None,
            "max_speed_ms": float(lap.max_speed) if lap.max_speed else None,
            "avg_cadence": int(lap.average_cadence) if lap.average_cadence else None,
            "avg_power_watts": int(lap.average_watts) if lap.average_watts else None,
            "elevation_gain_m": float(lap.total_elevation_gain) if lap.total_elevation_gain else None,
            "elevation_loss_m": None,  # Strava doesn't expose loss per lap
            "calories": int(lap.calories) if lap.calories else None,
        })

    return result


def fetch_streams(strava_activity_id: str) -> list[dict]:
    """
    Fetch time-series stream data for a single Strava activity.

    Strava returns streams sampled at variable intervals (typically 1–5s).
    Each stream type is a parallel list aligned by index.

    Costs 1 API request. Be mindful of the 100 req/15min rate limit.
    """
    client = _get_client()

    try:
        streams = client.get_activity_streams(
            int(strava_activity_id),
            types=_STREAM_TYPES,
            resolution="high",
        )
    except Exception as e:
        print(f"    [strava] Could not fetch streams for {strava_activity_id}: {e}")
        return []

    if not streams:
        return []

    # All stream lists are the same length; "time" is always seconds from start
    time_data = streams.get("time", None)
    if time_data is None:
        return []

    def get_stream(key: str) -> list:
        s = streams.get(key)
        return s.data if s else [None] * len(time_data.data)

    times = time_data.data
    heartrates = get_stream("heartrate")
    speeds = get_stream("velocity_smooth")
    cadences = get_stream("cadence")
    altitudes = get_stream("altitude")
    latlngs = get_stream("latlng")
    watts = get_stream("watts")
    distances = get_stream("distance")
    grades = get_stream("grade_smooth")

    result = []
    for i, t in enumerate(times):
        latlng = latlngs[i] if latlngs[i] else [None, None]
        result.append({
            "time_offset_s": int(t),
            "heart_rate": _safe_int(heartrates[i]),
            "speed_ms": _safe_float(speeds[i]),
            "cadence": _safe_int(cadences[i]),
            "altitude_m": _safe_float(altitudes[i]),
            "lat": _safe_float(latlng[0]) if latlng else None,
            "lng": _safe_float(latlng[1]) if latlng else None,
            "power_watts": _safe_int(watts[i]),
            "distance_m": _safe_float(distances[i]),
            "grade_pct": _safe_float(grades[i]),
        })

    return result


def _safe_int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError):
        return None


def _safe_float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (ValueError, TypeError):
        return None
