"""
Strava connector using stravalib.

Required env vars:
  STRAVA_CLIENT_ID
  STRAVA_CLIENT_SECRET
  STRAVA_REDIRECT_URI   (default: http://localhost/)

OAuth tokens are cached in strava_token.json next to this file.
On first run you will be prompted to authorise via a browser URL.
"""

import json
import os
import webbrowser
from datetime import datetime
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
        # Refresh if expired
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
        # First-time OAuth flow
        auth_url = client.authorization_url(client_id=client_id, redirect_uri=redirect_uri)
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
    if hasattr(dt, "utctimetuple"):
        # stravalib returns timezone-aware datetimes
        return dt.replace(tzinfo=None) if dt.tzinfo is None else dt.astimezone(None).replace(tzinfo=None)
    return None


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
        from datetime import timedelta
        end = start + timedelta(seconds=duration)

        sport_type_str = str(a.sport_type or a.type or "")
        sport = _map_sport(sport_type_str)
        name = a.name or sport.title()

        distance_m = float(a.distance) if a.distance else None
        elevation_m = float(a.total_elevation_gain) if a.total_elevation_gain else None
        avg_hr = int(a.average_heartrate) if a.average_heartrate else None
        max_hr = int(a.max_heartrate) if a.max_heartrate else None
        avg_power = int(a.average_watts) if a.average_watts else None
        avg_cadence = int(a.average_cadence) if a.average_cadence else None
        calories = int(a.calories) if a.calories else None
        avg_speed = float(a.average_speed) if a.average_speed else None

        activities.append(
            NormalizedActivity(
                start_time=start,
                end_time=end,
                duration_seconds=duration,
                sport_type=sport,
                name=name,
                source="strava",
                source_id=activity_id,
                distance_m=distance_m,
                elevation_gain_m=elevation_m,
                avg_heart_rate=avg_hr,
                max_heart_rate=max_hr,
                avg_power_watts=avg_power,
                avg_cadence=avg_cadence,
                calories=calories,
                avg_speed_ms=avg_speed,
            )
        )

    return activities
