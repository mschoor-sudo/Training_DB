"""
Sleep session sync logic.

Deduplication key: (date, source) — one record per night per source.
Unlike activity dedup (time-window fuzzy match), sleep has a natural
unique key so we do an exact match on date + source.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from db.models import SleepSession

SLEEP_FIELDS = [
    "sleep_start", "sleep_end", "duration_seconds",
    "deep_sleep_seconds", "light_sleep_seconds", "rem_sleep_seconds",
    "awake_seconds", "awake_count",
    "sleep_score", "sleep_score_qualifier", "avg_stress",
    "avg_spo2", "min_spo2",
    "avg_respiration_rate", "min_respiration_rate", "max_respiration_rate",
]


def upsert_sleep(session: Session, sleep: dict) -> tuple[str, SleepSession]:
    """
    Insert a new sleep session or update an existing one for the same date + source.

    Returns (status, row) where status is "inserted", "updated", or "skipped".
    """
    existing = (
        session.query(SleepSession)
        .filter(
            SleepSession.date == sleep["date"],
            SleepSession.source == sleep["source"],
        )
        .first()
    )

    if existing is None:
        row = SleepSession(**{k: sleep.get(k) for k in ["date", "source", "source_id"] + SLEEP_FIELDS})
        session.add(row)
        session.flush()
        return "inserted", row

    # Re-sync the same night: update with fresh values (Garmin sometimes finalises
    # scores after a delay, so a second sync may have better data)
    changed = False
    for field in SLEEP_FIELDS:
        new_val = sleep.get(field)
        if new_val is not None and getattr(existing, field) != new_val:
            setattr(existing, field, new_val)
            changed = True

    if not changed:
        return "skipped", existing

    existing.source_id = sleep["source_id"]
    existing.updated_at = datetime.utcnow()
    return "updated", existing


def sync_sleep(
    session: Session,
    nights: list[dict],
) -> dict[str, int]:
    """
    Upsert a list of sleep night dicts. Returns summary counts.
    """
    counts = {"inserted": 0, "updated": 0, "skipped": 0}
    for night in nights:
        status, _ = upsert_sleep(session, night)
        counts[status] += 1
    session.commit()
    return counts
