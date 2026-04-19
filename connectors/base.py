from dataclasses import dataclass, field
from datetime import datetime


# Normalized sport type strings shared across all connectors
SPORT_RUN = "run"
SPORT_RIDE = "ride"
SPORT_WALK = "walk"
SPORT_SWIM = "swim"
SPORT_STRENGTH = "strength"
SPORT_YOGA = "yoga"
SPORT_CARDIO = "cardio"
SPORT_OTHER = "other"


@dataclass
class NormalizedActivity:
    start_time: datetime      # UTC
    end_time: datetime        # UTC
    duration_seconds: int
    sport_type: str           # one of the SPORT_* constants above
    name: str
    source: str               # "peloton" | "garmin" | "strava"
    source_id: str            # platform-specific activity ID

    distance_m: float | None = None
    elevation_gain_m: float | None = None
    avg_heart_rate: int | None = None
    max_heart_rate: int | None = None
    avg_power_watts: int | None = None
    avg_cadence: int | None = None
    calories: int | None = None
    avg_speed_ms: float | None = None
