"""Replay a past day's prices as live events.

    python -m ingest.replay --day 2024-08-14 --start 05:00 --end 10:00 --bad-records

Each event is one publish time with all its prices, stamped with the time it was sent.
The app must label these as a replay.
"""

import argparse
import gzip
import logging
import tempfile
import time as clock
from datetime import UTC, date, datetime, time
from itertools import groupby
from pathlib import Path

from ingest.prices import REPLAY_DATES, SCHEMA, connect, download, http_session

log = logging.getLogger(__name__)

BAD_EVENT = 3  # The event that carries the bad records.


def read_events(content: str, start: time, end: time) -> list[list[list[str]]]:
    """Split a daily file into events, one per publish time, in the order published."""
    rows = [line.split(",") for line in content.removeprefix("\ufeff").splitlines()[1:]]
    rows = [r for r in rows if start <= published(r).time() < end]
    rows.sort(key=published)
    return [list(group) for _, group in groupby(rows, key=published)]


def published(row: list[str]) -> datetime:
    return datetime.fromisoformat(row[2])


def bad_records(event: list[list[str]]) -> list[list[str]]:
    """A repeated price, a missing price and an impossible price, all at one site."""
    good = next(r for r in event if r[3] == "OTA2201")
    later = published(good).isoformat(timespec="seconds")
    return [
        good,
        [*good[:2], later.replace("+", ".001+"), *good[3:6], ""],
        [*good[:2], later.replace("+", ".002+"), *good[3:6], "9999999"],
    ]


def send(cur, replay_id: str, number: int, event: list[list[str]]) -> None:
    emitted_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    cur.executemany(
        f"INSERT INTO {SCHEMA}.PRICE_EVENTS VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        [(replay_id, number, n, emitted_at, *row) for n, row in enumerate(event, start=1)],
    )


def load_day(day: date) -> str:
    with http_session() as session, tempfile.TemporaryDirectory() as tmp:
        found = download(session, Path(tmp), day, None)
        if found.status != "LOADED":
            raise ValueError(f"The source has no file for {day}")
        return gzip.decompress(found.path.read_bytes()).decode("utf-8-sig")


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay a past day's prices as live events.")
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    parser.add_argument("--start", type=time.fromisoformat, default=time(0))
    parser.add_argument("--end", type=time.fromisoformat, default=time.max)
    parser.add_argument("--seconds", type=float, default=30, help="pause between events")
    parser.add_argument("--bad-records", action="store_true", help="add bad rows to one event")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("snowflake").setLevel(logging.WARNING)
    if args.day not in REPLAY_DATES:
        days = ", ".join(str(d) for d in sorted(REPLAY_DATES))
        parser.error(f"only days left out of the history can be replayed: {days}")

    events = read_events(load_day(args.day), args.start, args.end)
    replay_id = f"{args.day}_{datetime.now(UTC):%Y%m%dT%H%M%S}"
    log.info("Replay %s: %s events", replay_id, len(events))
    with connect() as conn, conn.cursor() as cur:
        for number, event in enumerate(events, start=1):
            if args.bad_records and number == BAD_EVENT:
                event = event + bad_records(event)
            send(cur, replay_id, number, event)
            log.info("Sent event %s of %s: %s", number, len(events), event[0][2])
            clock.sleep(args.seconds)


if __name__ == "__main__":
    main()
