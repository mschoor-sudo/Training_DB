"""
Training DB — CLI entry point

Usage:
  python main.py sync                        # sync all sources
  python main.py sync --peloton              # only Peloton
  python main.py sync --garmin --strava      # Garmin + Strava
  python main.py sync --limit 20            # fetch 20 activities per source
  python main.py stats                       # show DB summary
"""

import argparse
import os
import sys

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

    print(f"\nProcessing {len(activities)} activities...")
    with get_session() as session:
        counts = process_all(session, activities)

    print(
        f"\nDone!\n"
        f"  {counts['inserted']:>4} inserted (new activities)\n"
        f"  {counts['merged']:>4} merged   (enriched existing records)\n"
        f"  {counts['skipped']:>4} skipped  (already up-to-date)\n"
    )


def cmd_stats(_args: argparse.Namespace) -> None:
    from db.database import get_session, init_db
    from db.models import Activity
    from sqlalchemy import func

    init_db()
    with get_session() as session:
        total = session.query(func.count(Activity.id)).scalar()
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

    print(f"\nTotal activities: {total}\n")
    print("By sport type:")
    for sport, count in by_sport:
        print(f"  {sport:<20} {count}")
    print("\nBy sources:")
    for sources, count in by_sources:
        print(f"  {sources:<30} {count}")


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

    # stats command
    subparsers.add_parser("stats", help="Show database summary statistics")

    args = parser.parse_args()

    if args.command == "sync":
        cmd_sync(args)
    elif args.command == "stats":
        cmd_stats(args)


if __name__ == "__main__":
    main()
