"""
Garmin Connect connector using python-garminconnect.

Required env vars:
  GARMIN_EMAIL
  GARMIN_PASSWORD

Garmin session tokens are cached automatically by the garth library
in ~/.garth so subsequent runs skip re-authentication.
"""

import os
from datetime import datetime, timedelta, timezone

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
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue
    return datetime.fromisoformat(dt_str.replace("Z", "").split(".")[0])


def _get_client():
    try:
        import garminconnect
    except ImportError:
        raise ImportError("garminconnect not installed. Run: pip install garminconnect")
    email = os.environ["GARMIN_EMAIL"]
    password = os.environ["GARMIN_PASSWORD"]
    client = garminconnect.Garmin(email, password)
    client.login()
    return client


def fetch(limit: int = 100) -> list[NormalizedActivity]:
    """Fetch up to `limit` activities from Garmin Connect."""
    client = _get_client()
    raw_activities = client.get_activities(0, limit)

    activities: list[NormalizedActivity] = []
    for a in raw_activities:
        activity_id = str(a.get("activityId", ""))
        start_str = a.get("startTimeGMT") or a.get("startTimeLocal", "")
        duration = int(a.get("duration") or a.get("elapsedDuration") or 0)

        try:
            start = _parse_dt(start_str)
        except (ValueError, TypeError):
            continue

        end = start + timedelta(seconds=duration)

        activity_type = (a.get("activityType") or {}).get("typeKey", "other")
        sport = _map_sport(activity_type)
        name = a.get("activityName") or sport.title()

        activities.append(
            NormalizedActivity(
                start_time=start,
                end_time=end,
                duration_seconds=duration,
                sport_type=sport,
                name=name,
                source="garmin",
                source_id=activity_id,
                distance_m=_safe_float(a.get("distance")),
                elevation_gain_m=_safe_float(a.get("elevationGain")),
                avg_heart_rate=_safe_int(a.get("averageHR")),
                max_heart_rate=_safe_int(a.get("maxHR")),
                avg_power_watts=_safe_int(a.get("avgPower")),
                avg_cadence=_safe_int(
                    a.get("averageRunningCadenceInStepsPerMinute")
                    or a.get("averageBikingCadenceInRevPerMinute")
                ),
                calories=_safe_int(a.get("calories")),
                avg_speed_ms=_safe_float(a.get("averageSpeed")),
            )
        )

    return activities


def fetch_laps(garmin_activity_id: str) -> list[dict]:
    """
    Fetch lap/split data for a single Garmin activity.

    Returns a list of dicts ready to be mapped to ActivityLap rows.
    Each lap represents one auto-split (default: 1 km for runs).
    """
    client = _get_client()

    try:
        data = client.get_activity_splits(garmin_activity_id)
    except Exception as e:
        print(f"    [garmin] Could not fetch laps for {garmin_activity_id}: {e}")
        return []

    lap_dtos = data.get("lapDTOs") or data.get("runSplits") or []
    laps = []
    for i, lap in enumerate(lap_dtos):
        start_str = lap.get("startTimeGMT") or lap.get("startTimeLocal")
        start = None
        if start_str:
            try:
                start = _parse_dt(start_str)
            except (ValueError, TypeError):
                pass

        laps.append({
            "lap_index": i,
            "start_time": start,
            "duration_seconds": _safe_float(lap.get("elapsedDuration") or lap.get("movingDuration")),
            "distance_m": _safe_float(lap.get("distance")),
            "avg_heart_rate": _safe_int(lap.get("averageHR")),
            "max_heart_rate": _safe_int(lap.get("maxHR")),
            "avg_speed_ms": _safe_float(lap.get("averageSpeed")),
            "max_speed_ms": _safe_float(lap.get("maxSpeed")),
            "avg_cadence": _safe_int(
                lap.get("averageRunCadence") or lap.get("averageBikingCadenceInRevPerMinute")
            ),
            "avg_power_watts": _safe_int(lap.get("avgPower")),
            "elevation_gain_m": _safe_float(lap.get("elevationGain")),
            "elevation_loss_m": _safe_float(lap.get("elevationLoss")),
            "calories": _safe_int(lap.get("calories")),
        })

    return laps


def fetch_streams(garmin_activity_id: str) -> list[dict]:
    """
    Fetch second-by-second time-series data for a single Garmin activity.

    Uses get_activity_details which returns activityDetailMetrics — a list
    of metric samples with a metricDescriptors header that maps column indices
    to field names.
    """
    client = _get_client()

    try:
        details = client.get_activity_details(garmin_activity_id, maxpoll=10)
    except Exception as e:
        print(f"    [garmin] Could not fetch streams for {garmin_activity_id}: {e}")
        return []

    descriptors = details.get("metricDescriptors", [])
    metrics_list = details.get("activityDetailMetrics", [])

    if not descriptors or not metrics_list:
        return []

    # Build index → field name mapping from Garmin's descriptor list
    # Common keys: directTimestamp, directLatitude, directLongitude,
    # directAltitude, directHeartRate, directSpeed, directCadence,
    # directDoubleCadence, directStrideLength, directPower, directDistance
    col_map: dict[int, str] = {}
    garmin_to_field = {
        "directTimestamp": "timestamp",
        "directLatitude": "lat",
        "directLongitude": "lng",
        "directAltitude": "altitude_m",
        "directHeartRate": "heart_rate",
        "directSpeed": "speed_ms",
        "directCadence": "cadence",
        "directDoubleCadence": "cadence",  # doubled cadence → halve it below
        "directPower": "power_watts",
        "directDistance": "distance_m",
        "directGrade": "grade_pct",
    }
    double_cadence_idx = None
    for d in descriptors:
        key = d.get("metricsIndex")
        name = d.get("key", "")
        if key is not None and name in garmin_to_field:
            col_map[key] = garmin_to_field[name]
            if name == "directDoubleCadence":
                double_cadence_idx = key

    # Parse each sample
    streams = []
    first_ts = None
    for sample in metrics_list:
        row_metrics = sample.get("metrics", [])
        row: dict = {}
        for idx, val in enumerate(row_metrics):
            field = col_map.get(idx)
            if field and val is not None:
                row[field] = val

        ts = row.pop("timestamp", None)
        if ts is None:
            continue
        ts_sec = int(ts) // 1000 if ts > 1e10 else int(ts)  # ms vs s
        if first_ts is None:
            first_ts = ts_sec
        time_offset = ts_sec - first_ts

        # Garmin doubles cadence for running (counts both feet); halve it
        if double_cadence_idx is not None and "cadence" in row:
            row["cadence"] = row["cadence"] / 2

        streams.append({"time_offset_s": time_offset, **row})

    return streams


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
