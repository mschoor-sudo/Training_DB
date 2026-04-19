"""
Training DB — CLI entry point

Usage:
  python main.py sync                         # sync all sources, summary only
  python main.py sync --laps                  # + fetch lap splits (recommended)
  python main.py sync --streams               # + fetch full time-series (large, slow)
  python main.py sync --sleep                 # + fetch last 30 nights of sleep (Garmin)
  python main.py sync --sleep --sleep-days 90 # fetch last 90 nights
  python main.py sync --peloton               # only Peloton
  python main.py sync --garmin --strava       # Garmin + Strava
  python main.py sync --limit 20             # fetch 20 activities per source
  python main.py stats                        # show DB summary
"""

import argparse

from dotenv import load_dotenv

load_dotenv()


def cmd_sync(args: argparse.Namespace) -> None:
    from db.database import get_session, init_db
    from sync.deduplicator import process_all
    from sync.fetcher import fetch_all

    # If no explicit source flags are set, default to all
    any_source = args.peloton or args.garmin or args.strava
    use_peloton = args.peloton if any_source else True
    use_garmin = args.garmin if any_source else True
    use_strava = args.strava if any_source else True

    if args.streams and not args.laps:
        # Streams implies laps (no point having streams without splits)
        args.laps = True

    init_db()

    activities = fetch_all(
        peloton=use_peloton,
        garmin=use_garmin,
        strava=use_strava,
        limit=args.limit,
    )

    if not activities:
        print("No activities fetched.")
        return

    mode_parts = []
    if args.laps:
        mode_parts.append("laps")
    if args.streams:
        mode_parts.append("streams")
    mode_str = " + ".join(mode_parts) if mode_parts else "summaries only"
    print(f"\nProcessing {len(activities)} activities ({mode_str})...")

    if args.streams:
        print("  Note: fetching streams makes 1 extra API call per new activity.")
        print("  Strava rate limit: 100 req/15 min — use --limit to stay safe.\n")

    with get_session() as session:
        counts = process_all(
            session,
            activities,
            fetch_laps=args.laps,
            fetch_streams=args.streams,
        )

    print(
        f"\nActivities done!\n"
        f"  {counts['inserted']:>4} inserted      (new activities)\n"
        f"  {counts['merged']:>4} merged        (enriched existing records)\n"
        f"  {counts['skipped']:>4} skipped       (already up-to-date)\n"
    )
    if args.laps:
        print(f"  {counts['laps']:>4} lap splits stored")
    if args.streams:
        print(f"  {counts['stream_points']:>4} stream data points stored")

    if args.sleep and use_garmin:
        _sync_sleep(args.sleep_days)
    elif args.sleep and not use_garmin:
        print("\nSkipping sleep sync — requires --garmin (sleep data only from Garmin).")


def _sync_sleep(days_back: int) -> None:
    from db.database import get_session
    from connectors.garmin import fetch_sleep
    from sync.sleep_sync import sync_sleep

    print(f"\nFetching sleep for last {days_back} nights from Garmin...")
    try:
        nights = fetch_sleep(days_back=days_back)
    except Exception as e:
        print(f"  Sleep fetch failed: {e}")
        return

    print(f"  {len(nights)} nights with data retrieved")
    with get_session() as session:
        counts = sync_sleep(session, nights)

    print(
        f"Sleep done!\n"
        f"  {counts['inserted']:>4} inserted\n"
        f"  {counts['updated']:>4} updated       (score/metrics finalised)\n"
        f"  {counts['skipped']:>4} skipped       (unchanged)\n"
    )


def cmd_stats(_args: argparse.Namespace) -> None:
    from sqlalchemy import func

    from db.database import get_session, init_db
    from db.models import Activity, ActivityLap, ActivityStream, SleepSession

    init_db()
    with get_session() as session:
        total = session.query(func.count(Activity.id)).scalar()
        total_laps = session.query(func.count(ActivityLap.id)).scalar()
        total_stream_pts = session.query(func.count(ActivityStream.id)).scalar()
        total_sleep = session.query(func.count(SleepSession.id)).scalar()

        avg_sleep_score = session.query(func.avg(SleepSession.sleep_score)).scalar()
        avg_sleep_hrs = session.query(func.avg(SleepSession.duration_seconds)).scalar()

        by_sport = (
            session.query(Activity.sport_type, func.count(Activity.id))
            .group_by(Activity.sport_type)
            .order_by(func.count(Activity.id).desc())
            .all()
        )
        by_sources = (
            session.query(Activity.sources, func.count(Activity.id))
            .group_by(Activity.sources)
            .order_by(func.count(Activity.id).desc())
            .all()
        )
        sleep_by_qualifier = (
            session.query(SleepSession.sleep_score_qualifier, func.count(SleepSession.id))
            .filter(SleepSession.sleep_score_qualifier.isnot(None))
            .group_by(SleepSession.sleep_score_qualifier)
            .order_by(func.count(SleepSession.id).desc())
            .all()
        )

    print(f"\nTotal activities:     {total}")
    print(f"Total lap splits:     {total_laps}")
    print(f"Total stream points:  {total_stream_pts}")
    print(f"Total sleep nights:   {total_sleep}")
    if avg_sleep_score:
        print(f"Avg sleep score:      {avg_sleep_score:.0f}/100")
    if avg_sleep_hrs:
        print(f"Avg sleep duration:   {avg_sleep_hrs / 3600:.1f} hours")

    print("\nBy sport type:")
    for sport, count in by_sport:
        print(f"  {sport:<20} {count}")

    print("\nBy sources (cross-platform merges):")
    for sources, count in by_sources:
        print(f"  {sources:<30} {count}")

    if sleep_by_qualifier:
        print("\nSleep quality distribution:")
        for qualifier, count in sleep_by_qualifier:
            print(f"  {qualifier:<12} {count} nights")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync fitness training data from Peloton, Garmin, and Strava into a local SQLite database."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # sync command
    sync_parser = subparsers.add_parser("sync", help="Fetch and sync activities from configured sources")
    sync_parser.add_argument("--peloton", action="store_true", help="Sync from Peloton")
    sync_parser.add_argument("--garmin", action="store_true", help="Sync from Garmin Connect")
    sync_parser.add_argument("--strava", action="store_true", help="Sync from Strava")
    sync_parser.add_argument("--limit", type=int, default=100, help="Max activities to fetch per source (default: 100)")
    sync_parser.add_argument("--laps", action="store_true", help="Fetch lap/split data for each activity (1 extra API call per activity)")
    sync_parser.add_argument("--streams", action="store_true", help="Fetch full time-series stream data (1 extra API call per activity, large data)")
    sync_parser.add_argument("--sleep", action="store_true", help="Fetch sleep data from Garmin (1 API call per night)")
    sync_parser.add_argument("--sleep-days", type=int, default=30, dest="sleep_days", help="How many nights of sleep to fetch (default: 30)")

    # stats command
    subparsers.add_parser("stats", help="Show database summary statistics")

    args = parser.parse_args()

    if args.command == "sync":
        cmd_sync(args)
    elif args.command == "stats":
        cmd_stats(args)


if __name__ == "__main__":
    main()
