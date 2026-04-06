"""
Peloton connector using pylotoncycle.

Required env vars:
  PELOTON_EMAIL
  PELOTON_PASSWORD
"""

import os
from datetime import datetime, timezone

from connectors.base import (
    SPORT_CARDIO,
    SPORT_RIDE,
    SPORT_RUN,
    SPORT_STRENGTH,
    SPORT_WALK,
    SPORT_YOGA,
    SPORT_OTHER,
    NormalizedActivity,
)

# pylotoncycle uses title-case fitness disciplines
_DISCIPLINE_MAP = {
    "Cycling": SPORT_RIDE,
    "Running": SPORT_RUN,
    "Walking": SPORT_WALK,
    "Strength": SPORT_STRENGTH,
    "Yoga": SPORT_YOGA,
    "Cardio": SPORT_CARDIO,
    "Stretching": SPORT_OTHER,
    "Meditation": SPORT_OTHER,
    "Bike Bootcamp": SPORT_RIDE,
    "Row": SPORT_CARDIO,
}


def _map_sport(fitness_discipline: str) -> str:
    return _DISCIPLINE_MAP.get(fitness_discipline, SPORT_OTHER)


def _ts_to_utc(epoch_seconds: int) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).replace(tzinfo=None)


def fetch(limit: int = 100) -> list[NormalizedActivity]:
    """Fetch up to `limit` workouts from Peloton."""
    try:
        import pylotoncycle
    except ImportError:
        raise ImportError("pylotoncycle not installed. Run: pip install pylotoncycle")

    email = os.environ["PELOTON_EMAIL"]
    password = os.environ["PELOTON_PASSWORD"]

    py = pylotoncycle.PylotonCycle(email, password)
    workouts = py.GetWorkoutList(limit)

    activities: list[NormalizedActivity] = []
    for w in workouts:
        workout_id = w.get("id", "")
        created_at = w.get("created_at") or w.get("start_time", 0)
        duration = w.get("duration", 0)

        start = _ts_to_utc(int(created_at))
        end = _ts_to_utc(int(created_at) + int(duration))

        discipline = w.get("fitness_discipline_display_name") or w.get("fitness_discipline", "")
        sport = _map_sport(discipline)

        title = w.get("ride", {}).get("title") or w.get("name") or discipline or "Peloton Workout"

        # Performance metrics from the workout summary
        perf = w.get("total_work", 0)  # joules — skip, use avg_power instead
        metrics = w.get("workout_metrics_details", {}) or {}
        avg_power = _safe_int(metrics.get("avg_power") or w.get("avg_power"))
        avg_cadence = _safe_int(metrics.get("avg_cadence") or w.get("avg_cadence"))
        avg_hr = _safe_int(metrics.get("avg_heart_rate") or w.get("avg_heart_rate"))
        max_hr = _safe_int(metrics.get("max_heart_rate") or w.get("max_heart_rate"))
        calories = _safe_int(w.get("calories_burned") or w.get("total_calories"))

        # Running/walking workouts may have distance in metres
        distance_m = None
        if w.get("distance"):
            # Peloton stores distance in miles for treadmill
            miles = float(w["distance"])
            distance_m = miles * 1609.344

        activities.append(
            NormalizedActivity(
                start_time=start,
                end_time=end,
                duration_seconds=int(duration),
                sport_type=sport,
                name=title,
                source="peloton",
                source_id=workout_id,
                distance_m=distance_m,
                avg_heart_rate=avg_hr,
                max_heart_rate=max_hr,
                avg_power_watts=avg_power,
                avg_cadence=avg_cadence,
                calories=calories,
            )
        )

    return activities


def _safe_int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError):
        return None
