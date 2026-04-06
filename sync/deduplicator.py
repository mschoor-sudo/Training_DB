"""
Deduplication, merging, and lap/stream storage logic.

Two activities are considered the same workout when their start times are
within DEDUP_WINDOW_SECONDS of each other AND their sport types match
(or one of them is unknown/other).

When a duplicate is detected the existing DB record is enriched with
the best available value for each field, using the source priority
defined in FIELD_PRIORITY.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from connectors.base import NormalizedActivity
from db.models import Activity, ActivityLap, ActivityStream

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


def _source_rank(field: str, source: str) -> int:
    priority = FIELD_PRIORITY.get(field, [])
    try:
        return priority.index(source)
    except ValueError:
        return len(priority)


def _pick_value(field: str, existing_value, existing_source: str, new_value, new_source: str):
    if existing_value is None:
        return new_value
    if new_value is None:
        return existing_value
    if _source_rank(field, new_source) < _source_rank(field, existing_source):
        return new_value
    return existing_value


def _find_duplicate(session: Session, activity: NormalizedActivity) -> Activity | None:
    window_start = activity.start_time - timedelta(seconds=DEDUP_WINDOW_SECONDS)
    window_end = activity.start_time + timedelta(seconds=DEDUP_WINDOW_SECONDS)

    candidates = (
        session.query(Activity)
        .filter(Activity.start_time >= window_start, Activity.start_time <= window_end)
        .all()
    )

    for candidate in candidates:
        if (
            candidate.sport_type == activity.sport_type
            or candidate.sport_type == "other"
            or activity.sport_type == "other"
        ):
            return candidate
    return None


def _sources_list(activity: Activity) -> list[str]:
    return [s for s in activity.sources.split(",") if s]


def upsert(session: Session, activity: NormalizedActivity) -> tuple[str, Activity]:
    """
    Insert a new activity or merge into an existing one.

    Returns (status, activity_row) where status is "inserted", "merged", or "skipped".
    """
    source_id_col = f"source_{activity.source}_id"
    existing_by_source = (
        session.query(Activity)
        .filter(getattr(Activity, source_id_col) == activity.source_id)
        .first()
    )
    if existing_by_source:
        return "skipped", existing_by_source

    duplicate = _find_duplicate(session, activity)

    if duplicate is None:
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
        session.flush()  # get the row.id before returning
        return "inserted", row

    # Merge into existing record
    existing_sources = _sources_list(duplicate)
    primary_source = existing_sources[0] if existing_sources else activity.source

    for field in ["distance_m", "elevation_gain_m", "avg_heart_rate", "max_heart_rate",
                  "avg_power_watts", "avg_cadence", "calories", "avg_speed_ms"]:
        current = getattr(duplicate, field)
        incoming = getattr(activity, field)
        best = _pick_value(field, current, primary_source, incoming, activity.source)
        setattr(duplicate, field, best)

    if not duplicate.name or duplicate.name == duplicate.sport_type.title():
        duplicate.name = activity.name

    setattr(duplicate, source_id_col, activity.source_id)

    if activity.source not in existing_sources:
        existing_sources.append(activity.source)
    duplicate.sources = ",".join(existing_sources)
    duplicate.updated_at = datetime.utcnow()

    return "merged", duplicate


def save_laps(session: Session, activity_row: Activity, laps: list[dict], source: str) -> int:
    """
    Persist lap data for an activity. Replaces existing laps from the same source.

    Returns the number of laps saved.
    """
    if not laps:
        return 0

    # Remove any previous laps from this source so re-syncing is idempotent
    session.query(ActivityLap).filter(
        ActivityLap.activity_id == activity_row.id,
        ActivityLap.source == source,
    ).delete()

    for lap in laps:
        session.add(ActivityLap(
            activity_id=activity_row.id,
            source=source,
            lap_index=lap.get("lap_index", 0),
            start_time=lap.get("start_time"),
            duration_seconds=lap.get("duration_seconds"),
            distance_m=lap.get("distance_m"),
            avg_heart_rate=lap.get("avg_heart_rate"),
            max_heart_rate=lap.get("max_heart_rate"),
            avg_speed_ms=lap.get("avg_speed_ms"),
            max_speed_ms=lap.get("max_speed_ms"),
            avg_cadence=lap.get("avg_cadence"),
            avg_power_watts=lap.get("avg_power_watts"),
            elevation_gain_m=lap.get("elevation_gain_m"),
            elevation_loss_m=lap.get("elevation_loss_m"),
            calories=lap.get("calories"),
        ))

    return len(laps)


def save_streams(session: Session, activity_row: Activity, streams: list[dict], source: str) -> int:
    """
    Persist stream data for an activity. Replaces existing streams from the same source.

    Returns the number of data points saved.
    """
    if not streams:
        return 0

    session.query(ActivityStream).filter(
        ActivityStream.activity_id == activity_row.id,
        ActivityStream.source == source,
    ).delete()

    for point in streams:
        session.add(ActivityStream(
            activity_id=activity_row.id,
            source=source,
            time_offset_s=point["time_offset_s"],
            heart_rate=point.get("heart_rate"),
            speed_ms=point.get("speed_ms"),
            cadence=point.get("cadence"),
            altitude_m=point.get("altitude_m"),
            distance_m=point.get("distance_m"),
            grade_pct=point.get("grade_pct"),
            power_watts=point.get("power_watts"),
            lat=point.get("lat"),
            lng=point.get("lng"),
        ))

    return len(streams)


def process_all(
    session: Session,
    activities: list[NormalizedActivity],
    fetch_laps: bool = False,
    fetch_streams: bool = False,
) -> dict[str, int]:
    """
    Upsert activities and optionally fetch/store laps and streams.

    Returns summary counts.
    """
    from sync.fetcher import fetch_laps_for_activity, fetch_streams_for_activity

    counts = {"inserted": 0, "merged": 0, "skipped": 0, "laps": 0, "stream_points": 0}

    for activity in activities:
        status, row = upsert(session, activity)
        counts[status] += 1

        # Fetch laps/streams for new or merged activities (not skipped ones that we already have)
        if status in ("inserted", "merged"):
            if fetch_laps:
                laps = fetch_laps_for_activity(activity.source, activity.source_id)
                counts["laps"] += save_laps(session, row, laps, activity.source)

            if fetch_streams:
                streams = fetch_streams_for_activity(activity.source, activity.source_id)
                counts["stream_points"] += save_streams(session, row, streams, activity.source)

    session.commit()
    return counts
