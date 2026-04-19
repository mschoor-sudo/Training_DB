from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Activity(Base):
    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Timing — used for dedup matching
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)

    # Activity metadata
    sport_type: Mapped[str] = mapped_column(String, nullable=False)  # run, ride, walk, strength, ...
    name: Mapped[str] = mapped_column(String, nullable=False)

    # Performance fields — nullable because not all platforms provide all fields
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_heart_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_heart_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_power_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_cadence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    calories: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_speed_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Source tracking
    source_peloton_id: Mapped[str | None] = mapped_column(String, nullable=True, unique=True)
    source_garmin_id: Mapped[str | None] = mapped_column(String, nullable=True, unique=True)
    source_strava_id: Mapped[str | None] = mapped_column(String, nullable=True, unique=True)
    sources: Mapped[str] = mapped_column(String, nullable=False)  # e.g. "garmin,strava"

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    laps: Mapped[list["ActivityLap"]] = relationship(
        "ActivityLap", back_populates="activity", cascade="all, delete-orphan"
    )
    streams: Mapped[list["ActivityStream"]] = relationship(
        "ActivityStream", back_populates="activity", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Activity id={self.id} sport={self.sport_type} start={self.start_time} sources={self.sources}>"


class ActivityLap(Base):
    """
    Per-km (or per-lap) split data for an activity.

    Useful for pace-per-km, HR-per-km, and split progression analytics.
    Garmin and Strava both provide this; Peloton does not.
    """
    __tablename__ = "activity_laps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    activity_id: Mapped[int] = mapped_column(Integer, ForeignKey("activities.id"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String, nullable=False)  # "garmin" | "strava"

    lap_index: Mapped[int] = mapped_column(Integer, nullable=False)  # 0-based
    start_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)

    avg_heart_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_heart_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_speed_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_speed_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_cadence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_power_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_loss_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    calories: Mapped[int | None] = mapped_column(Integer, nullable=True)

    activity: Mapped["Activity"] = relationship("Activity", back_populates="laps")

    def __repr__(self) -> str:
        pace = None
        if self.avg_speed_ms and self.avg_speed_ms > 0:
            pace = f"{1000 / self.avg_speed_ms / 60:.2f} min/km"
        return f"<Lap #{self.lap_index} dist={self.distance_m}m pace={pace} hr={self.avg_heart_rate}>"


class ActivityStream(Base):
    """
    Second-by-second (or GPS-point-by-point) time-series data for an activity.

    Enables HR vs pace within a single run, elevation profiles, route maps, etc.
    Can be large — a 1-hour run at 1Hz = ~3600 rows per activity.

    Fetch with: python main.py sync --streams
    """
    __tablename__ = "activity_streams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    activity_id: Mapped[int] = mapped_column(Integer, ForeignKey("activities.id"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String, nullable=False)  # "garmin" | "strava"

    # Offset from activity start — the primary key for time-series queries
    time_offset_s: Mapped[int] = mapped_column(Integer, nullable=False)

    heart_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)    # bpm
    speed_ms: Mapped[float | None] = mapped_column(Float, nullable=True)      # m/s
    cadence: Mapped[int | None] = mapped_column(Float, nullable=True)         # spm or rpm
    altitude_m: Mapped[float | None] = mapped_column(Float, nullable=True)    # metres
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)    # cumulative metres
    grade_pct: Mapped[float | None] = mapped_column(Float, nullable=True)     # % gradient
    power_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)   # watts
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)           # GPS latitude
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)           # GPS longitude

    activity: Mapped["Activity"] = relationship("Activity", back_populates="streams")

    def __repr__(self) -> str:
        return f"<Stream t={self.time_offset_s}s hr={self.heart_rate} speed={self.speed_ms}>"


class SleepSession(Base):
    """
    One night of sleep data from Garmin Connect.

    Deduplication key: (date, source) — one record per night per source.
    Only Garmin provides sleep data; Strava and Peloton do not.
    """
    __tablename__ = "sleep_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # The calendar date this sleep night belongs to (date of wake-up morning)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String, nullable=False)          # "garmin"
    source_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)

    sleep_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # UTC
    sleep_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)    # UTC

    # Durations in seconds
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)   # total sleep (excl. awake)
    deep_sleep_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    light_sleep_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rem_sleep_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    awake_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    awake_count: Mapped[int | None] = mapped_column(Integer, nullable=True)        # times woken

    # Scores and wellness metrics
    sleep_score: Mapped[int | None] = mapped_column(Integer, nullable=True)        # 0–100
    sleep_score_qualifier: Mapped[str | None] = mapped_column(String, nullable=True)  # EXCELLENT/GOOD/FAIR/POOR
    avg_stress: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Overnight physiology
    avg_spo2: Mapped[float | None] = mapped_column(Float, nullable=True)           # blood O₂ %
    min_spo2: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_respiration_rate: Mapped[float | None] = mapped_column(Float, nullable=True)  # breaths/min
    min_respiration_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_respiration_rate: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self) -> str:
        hours = f"{self.duration_seconds / 3600:.1f}h" if self.duration_seconds else "?"
        return f"<SleepSession date={self.date.date()} source={self.source} duration={hours} score={self.sleep_score}>"
