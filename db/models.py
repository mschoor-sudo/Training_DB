from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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

    def __repr__(self) -> str:
        return f"<Activity id={self.id} sport={self.sport_type} start={self.start_time} sources={self.sources}>"
