"""
Orchestrates fetching from all three connectors, plus optional laps/streams.
"""

from connectors.base import NormalizedActivity


def fetch_all(
    peloton: bool = True,
    garmin: bool = True,
    strava: bool = True,
    limit: int = 100,
) -> list[NormalizedActivity]:
    """Fetch summary activities from all requested sources."""
    activities: list[NormalizedActivity] = []

    if peloton:
        print("Fetching from Peloton...")
        try:
            from connectors.peloton import fetch as peloton_fetch
            results = peloton_fetch(limit=limit)
            print(f"  {len(results)} workouts retrieved")
            activities.extend(results)
        except Exception as e:
            print(f"  Peloton fetch failed: {e}")

    if garmin:
        print("Fetching from Garmin Connect...")
        try:
            from connectors.garmin import fetch as garmin_fetch
            results = garmin_fetch(limit=limit)
            print(f"  {len(results)} activities retrieved")
            activities.extend(results)
        except Exception as e:
            print(f"  Garmin fetch failed: {e}")

    if strava:
        print("Fetching from Strava...")
        try:
            from connectors.strava import fetch as strava_fetch
            results = strava_fetch(limit=limit)
            print(f"  {len(results)} activities retrieved")
            activities.extend(results)
        except Exception as e:
            print(f"  Strava fetch failed: {e}")

    # Sort oldest-first so earlier records are inserted before later ones
    activities.sort(key=lambda a: a.start_time)
    return activities


def fetch_laps_for_activity(source: str, source_id: str) -> list[dict]:
    """Fetch lap splits for a single activity from the appropriate connector."""
    if source == "garmin":
        from connectors.garmin import fetch_laps
        return fetch_laps(source_id)
    if source == "strava":
        from connectors.strava import fetch_laps
        return fetch_laps(source_id)
    return []  # Peloton doesn't provide lap splits


def fetch_streams_for_activity(source: str, source_id: str) -> list[dict]:
    """Fetch time-series stream data for a single activity."""
    if source == "garmin":
        from connectors.garmin import fetch_streams
        return fetch_streams(source_id)
    if source == "strava":
        from connectors.strava import fetch_streams
        return fetch_streams(source_id)
    return []
