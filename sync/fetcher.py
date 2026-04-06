"""
Orchestrates fetching from all three connectors.
"""

from connectors.base import NormalizedActivity


def fetch_all(
    peloton: bool = True,
    garmin: bool = True,
    strava: bool = True,
    limit: int = 100,
) -> list[NormalizedActivity]:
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
