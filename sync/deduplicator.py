"""
Deduplication and merging logic.

Two activities are considered the same workout when their start times are
within DEDUP_WINDOW_SECONDS of each other AND their sport types match
(or one of them is unknown/other).

When a duplicate is detected the existing DB record is enriched with
the best available value for each field, using the source priority
defined in FIELD_PRIORITY.
"""

from dataclasses import fields as dataclass_fields
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from connectors.base import NormalizedActivity
from db.models import Activity

# Two activities starting within this window are treated as duplicates
DEDUP_WINDOW_SECONDS = 120  # 2 minutes

# Field-level source priority: first source in the list wins when both have a value
FIELD_PRIORITY: dict[str, list[str]] = {
    "distance_m": ["garmin", "strava", "peloton"],
    "elevation_gain_m": ["garmin", "strava", "peloton"],
    "avg_heart_rate": ["garmin", "strava", "peloton"],
    "max_heart_rate": ["garmin", "strava", "peloton"],
    "avg_speed_ms": ["garmin", "strava", "peloton"],
    "avg_power_watts": ["peloton", "garmin", "strava"],
    "avg_cadence": ["peloton", "garmin", "strava"],
    "calories": ["garmin", "peloton", "strava"],
}

# Fields not in FIELD_PRIORITY just take the first non-None value (no preference)
_SIMPLE_FIELDS = ["name", "end_time", "duration_seconds"]


def _source_rank(field: str, source: str) -> int:
    """Lower rank = higher priority."""
    priority = FIELD_PRIORITY.get(field, [])
    try:
        return priority.index(source)
    except ValueError:
        return len(priority)  # unknown source goes last


def _pick_value(field: str, existing_value, existing_source: str, new_value, new_source: str):
    """Return whichever value should be stored based on source priority."""
    if existing_value is None:
        return new_value
    if new_value is None:
        return existing_value
    # Both have values — use priority
    if _source_rank(field, new_source) < _source_rank(field, existing_source):
        return new_value
    return existing_value


def _find_duplicate(session: Session, activity: NormalizedActivity) -> Activity | None:
    """Query for an existing activity that overlaps with the given one."""
    window_start = activity.start_time - timedelta(seconds=DEDUP_WINDOW_SECONDS)
    window_end = activity.start_time + timedelta(seconds=DEDUP_WINDOW_SECONDS)

    candidates = (
        session.query(Activity)
        .filter(Activity.start_time >= window_start, Activity.start_time <= window_end)
        .all()
    )

    for candidate in candidates:
        # Sport types must match (unless one is "other")
        if (
            candidate.sport_type == activity.sport_type
            or candidate.sport_type == "other"
            or activity.sport_type == "other"
        ):
            return candidate
    return None


def _sources_list(activity: Activity) -> list[str]:
    return [s for s in activity.sources.split(",") if s]


def upsert(session: Session, activity: NormalizedActivity) -> str:
    """
    Insert a new activity or merge into an existing one.

    Returns one of: "inserted", "merged", "skipped"
    """
    # Guard: don't insert duplicates from the same source
    source_id_col = f"source_{activity.source}_id"
    existing_by_source = (
        session.query(Activity)
        .filter(getattr(Activity, source_id_col) == activity.source_id)
        .first()
    )
    if existing_by_source:
        return "skipped"

    duplicate = _find_duplicate(session, activity)

    if duplicate is None:
        # Insert new row
        row = Activity(
            start_time=activity.start_time,
            end_time=activity.end_time,
            duration_seconds=activity.duration_seconds,
            sport_type=activity.sport_type,
            name=activity.name,
            distance_m=activity.distance_m,
            elevation_gain_m=activity.elevation_gain_m,
            avg_heart_rate=activity.avg_heart_rate,
            max_heart_rate=activity.max_heart_rate,
            avg_power_watts=activity.avg_power_watts,
            avg_cadence=activity.avg_cadence,
            calories=activity.calories,
            avg_speed_ms=activity.avg_speed_ms,
            **{source_id_col: activity.source_id},
            sources=activity.source,
        )
        session.add(row)
        return "inserted"

    # Merge into existing record
    existing_sources = _sources_list(duplicate)
    primary_source = existing_sources[0] if existing_sources else activity.source

    for field in ["distance_m", "elevation_gain_m", "avg_heart_rate", "max_heart_rate",
                  "avg_power_watts", "avg_cadence", "calories", "avg_speed_ms"]:
        current = getattr(duplicate, field)
        incoming = getattr(activity, field)
        best = _pick_value(field, current, primary_source, incoming, activity.source)
        setattr(duplicate, field, best)

    # Simple fields: take incoming if current is missing
    if not duplicate.name or duplicate.name == duplicate.sport_type.title():
        duplicate.name = activity.name

    # Record the new source ID
    setattr(duplicate, source_id_col, activity.source_id)

    # Update sources list
    if activity.source not in existing_sources:
        existing_sources.append(activity.source)
    duplicate.sources = ",".join(existing_sources)
    duplicate.updated_at = datetime.utcnow()

    return "merged"


def process_all(session: Session, activities: list[NormalizedActivity]) -> dict[str, int]:
    """Upsert a list of activities and return a summary count."""
    counts = {"inserted": 0, "merged": 0, "skipped": 0}
    for activity in activities:
        result = upsert(session, activity)
        counts[result] += 1
    session.commit()
    return counts
