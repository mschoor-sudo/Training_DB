"""
Garmin Connect connector using python-garminconnect.

Required env vars:
  GARMIN_EMAIL
  GARMIN_PASSWORD

Garmin session tokens are cached automatically by the garth library
in ~/.garth so subsequent runs skip re-authentication.
"""

import os
from datetime import datetime, timezone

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

# Garmin activity type strings → normalized sport types
_ACTIVITY_TYPE_MAP = {
    "running": SPORT_RUN,
    "trail_running": SPORT_RUN,
    "treadmill_running": SPORT_RUN,
    "cycling": SPORT_RIDE,
    "indoor_cycling": SPORT_RIDE,
    "road_biking": SPORT_RIDE,
    "mountain_biking": SPORT_RIDE,
    "walking": SPORT_WALK,
    "hiking": SPORT_WALK,
    "swimming": SPORT_SWIM,
    "lap_swimming": SPORT_SWIM,
    "open_water_swimming": SPORT_SWIM,
    "strength_training": SPORT_STRENGTH,
    "yoga": SPORT_YOGA,
    "cardio": SPORT_CARDIO,
    "fitness_equipment": SPORT_CARDIO,
    "elliptical": SPORT_CARDIO,
    "rowing": SPORT_CARDIO,
    "other": SPORT_OTHER,
}


def _map_sport(activity_type: str) -> str:
    return _ACTIVITY_TYPE_MAP.get(activity_type.lower(), SPORT_OTHER)


def _parse_dt(dt_str: str) -> datetime:
    """Parse Garmin datetime string (ISO-like) to naive UTC datetime."""
    if not dt_str:
        raise ValueError("Empty datetime string")
    # Garmin returns strings like "2024-03-15 08:30:00" or "2024-03-15T08:30:00.0"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue
    # Fallback: strip trailing fractional seconds
    return datetime.fromisoformat(dt_str.replace("Z", "").split(".")[0])


def fetch(limit: int = 100) -> list[NormalizedActivity]:
    """Fetch up to `limit` activities from Garmin Connect."""
    try:
        import garminconnect
    except ImportError:
        raise ImportError("garminconnect not installed. Run: pip install garminconnect")

    email = os.environ["GARMIN_EMAIL"]
    password = os.environ["GARMIN_PASSWORD"]

    client = garminconnect.Garmin(email, password)
    client.login()

    raw_activities = client.get_activities(0, limit)

    activities: list[NormalizedActivity] = []
    for a in raw_activities:
        activity_id = str(a.get("activityId", ""))
        start_str = a.get("startTimeGMT") or a.get("startTimeLocal", "")
        duration = int(a.get("duration") or a.get("elapsedDuration") or 0)

        try:
            start = _parse_dt(start_str)
        except (ValueError, TypeError):
            continue  # skip activities with unparseable timestamps

        from datetime import timedelta
        end = start + timedelta(seconds=duration)

        activity_type = (a.get("activityType") or {}).get("typeKey", "other")
        sport = _map_sport(activity_type)
        name = a.get("activityName") or sport.title()

        distance_m = _safe_float(a.get("distance"))
        elevation_m = _safe_float(a.get("elevationGain"))
        avg_hr = _safe_int(a.get("averageHR"))
        max_hr = _safe_int(a.get("maxHR"))
        avg_power = _safe_int(a.get("avgPower"))
        avg_cadence = _safe_int(a.get("averageRunningCadenceInStepsPerMinute") or a.get("averageBikingCadenceInRevPerMinute"))
        calories = _safe_int(a.get("calories"))
        avg_speed = _safe_float(a.get("averageSpeed"))  # m/s

        activities.append(
            NormalizedActivity(
                start_time=start,
                end_time=end,
                duration_seconds=duration,
                sport_type=sport,
                name=name,
                source="garmin",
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
