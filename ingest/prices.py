"""Load the Electricity Authority's daily dispatch price files into Snowflake.

    python -m ingest.prices --start 2026-07-01 --end 2026-07-31

Files are loaded in monthly batches. Each batch is one transaction that also
records which files it holds, so a run can stop at any point and be repeated
without gaps or duplicates.
"""

import argparse
import gzip
import logging
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

log = logging.getLogger(__name__)

BASE_URL = "https://emidatasets.blob.core.windows.net/publicdata/Datasets/Wholesale/DispatchAndPricing/DispatchEnergyPrices"

HEADER = (
    b"TradingDate,TradingPeriod,PublishDateTime,PointOfConnection,"
    b"Island,IsProxyPriceFlag,DollarsPerMegawattHour"
)
SCHEMA = "BOOTCAMP.STUDENT_YIMU_CAPSTONE"
HISTORY_YEARS = 3

# The demo sends these days as live events, so they must not be loaded as history.
REPLAY_DATES = frozenset({date(2024, 8, 14), date(2026, 7, 11)})


@dataclass(frozen=True)
class PriceFile:
    day: date
    status: str  # LOADED, MISSING or UNCHANGED
    path: Path | None = None
    etag: str | None = None
    rows: int | None = None

    @property
    def name(self) -> str:
        return file_name(self.day)


def file_name(day: date) -> str:
    return f"{day:%Y%m%d}_DispatchEnergyPrices.csv"


def latest_day() -> date:
    """Yesterday in New Zealand, the newest day the source can have in full."""
    return datetime.now(ZoneInfo("Pacific/Auckland")).date() - timedelta(days=1)


def history_start(end: date) -> date:
    try:
        return end.replace(year=end.year - HISTORY_YEARS) + timedelta(days=1)
    except ValueError:  # 29 February
        return date(end.year - HISTORY_YEARS, 3, 1)


def month_ranges(start: date, end: date) -> list[tuple[date, date]]:
    ranges = []
    while start <= end:
        next_month = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
        ranges.append((start, min(end, next_month - timedelta(days=1))))
        start = next_month
    return ranges


def http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def download(session: requests.Session, folder: Path, day: date, etag: str | None) -> PriceFile:
    headers = {"If-None-Match": etag} if etag else {}
    url = f"{BASE_URL}/{day.year}/{file_name(day)}"
    response = session.get(url, headers=headers, timeout=60)
    if response.status_code == 404:
        return PriceFile(day, "MISSING")
    if response.status_code == 304:
        return PriceFile(day, "UNCHANGED")
    response.raise_for_status()

    # Snowflake ignores column-count mismatches in this kind of load, so check here.
    lines = response.content.removeprefix(b"\xef\xbb\xbf").splitlines()
    if not lines or lines[0] != HEADER:
        raise ValueError(f"{file_name(day)}: unexpected header {lines[:1]}")
    for number, line in enumerate(lines[1:], start=2):
        if line.count(b",") != HEADER.count(b","):
            raise ValueError(f"{file_name(day)}: wrong number of columns on line {number}")
    if len(lines) == 1:
        raise ValueError(f"{file_name(day)}: no data rows")

    path = folder / f"{file_name(day)}.gz"
    path.write_bytes(gzip.compress(response.content))
    return PriceFile(day, "LOADED", path, response.headers.get("ETag"), len(lines) - 1)


def loaded_etags(cur, start: date, end: date) -> dict[date, str | None]:
    cur.execute(
        f"SELECT TRADING_DATE, ETAG FROM {SCHEMA}.PRICE_FILE_LOADS "
        "WHERE STATUS = 'LOADED' AND TRADING_DATE BETWEEN %s AND %s",
        (start, end),
    )
    return dict(cur.fetchall())


def save_batch(cur, files: list[PriceFile], folder: Path) -> None:
    """Replace these files' rows and log entries in a single transaction."""
    new = [f for f in files if f.status == "LOADED"]
    stage = f"@{SCHEMA}.PRICE_FILES/{folder.name}"
    names = [f.name for f in files]
    marks = ", ".join(["%s"] * len(names))
    try:
        if new:
            cur.execute(
                f"PUT 'file://{folder.as_posix()}/*.gz' {stage} "
                "SOURCE_COMPRESSION = GZIP AUTO_COMPRESS = FALSE"
            )
        cur.execute("BEGIN")
        cur.execute(f"UPDATE {SCHEMA}.PRICE_LOAD_LOCK SET LOCKED_AT = CURRENT_TIMESTAMP()")
        if new:
            new_names = [f.name for f in new]
            new_marks = ", ".join(["%s"] * len(new_names))
            cur.execute(
                f"DELETE FROM {SCHEMA}.DISPATCH_PRICES WHERE SOURCE_FILE IN ({new_marks})",
                new_names,
            )
            copy_files(cur, stage, new)
        cur.execute(f"DELETE FROM {SCHEMA}.PRICE_FILE_LOADS WHERE SOURCE_FILE IN ({marks})", names)
        cur.executemany(
            f"INSERT INTO {SCHEMA}.PRICE_FILE_LOADS "
            "(SOURCE_FILE, TRADING_DATE, STATUS, ETAG, ROW_COUNT, CHECKED_AT) "
            "VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP())",
            [(f.name, f.day, f.status, f.etag, f.rows) for f in files],
        )
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        if new:
            cur.execute(f"REMOVE {stage}")


def copy_files(cur, stage: str, files: list[PriceFile]) -> None:
    cur.execute(
        f"""
        COPY INTO {SCHEMA}.DISPATCH_PRICES
        FROM (
            SELECT $1, $2, $3, $4, $5, $6, $7,
                   REPLACE(SPLIT_PART(METADATA$FILENAME, '/', -1), '.gz', ''),
                   METADATA$FILE_ROW_NUMBER,
                   METADATA$START_SCAN_TIME
            FROM {stage}/
        )
        FILE_FORMAT = (FORMAT_NAME = '{SCHEMA}.PRICE_CSV')
        ON_ERROR = ABORT_STATEMENT
        FORCE = TRUE
        """
    )
    expected = {f.name: f.rows for f in files}
    marks = ", ".join(["%s"] * len(expected))
    cur.execute(
        f"SELECT SOURCE_FILE, COUNT(*) FROM {SCHEMA}.DISPATCH_PRICES "
        f"WHERE SOURCE_FILE IN ({marks}) GROUP BY SOURCE_FILE",
        list(expected),
    )
    actual = dict(cur.fetchall())
    if actual != expected:
        wrong = sorted(n for n in expected if actual.get(n) != expected[n])
        raise RuntimeError(f"Row counts differ from the downloaded files: {wrong}")


def load_range(conn, start: date, end: date, *, recheck: bool = False, workers: int = 4) -> dict:
    """Load the files in a date range. With recheck, also reload files the source has revised."""
    totals = {"loaded": 0, "rows": 0, "missing": 0, "unchanged": 0}
    with http_session() as session, conn.cursor() as cur:
        for first, last in month_ranges(start, end):
            done = loaded_etags(cur, first, last)
            days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
            days = [d for d in days if d not in REPLAY_DATES]
            wanted = [d for d in days if recheck or d not in done]
            totals["unchanged"] += len(days) - len(wanted)
            with tempfile.TemporaryDirectory(prefix="prices_") as tmp:
                fetch = partial(download, session, Path(tmp))
                with ThreadPoolExecutor(workers) as pool:
                    files = list(pool.map(fetch, wanted, [done.get(d) for d in wanted]))
                totals["unchanged"] += sum(f.status == "UNCHANGED" for f in files)
                # Keep rows already loaded if the source later drops the file.
                files = [
                    f
                    for f in files
                    if f.status == "LOADED" or (f.status == "MISSING" and f.day not in done)
                ]
                if files:
                    save_batch(cur, files, Path(tmp))
            totals["loaded"] += sum(f.status == "LOADED" for f in files)
            totals["rows"] += sum(f.rows or 0 for f in files)
            totals["missing"] += sum(f.status == "MISSING" for f in files)
            log.info("%s to %s done. Running totals: %s", first, last, totals)
    return totals


def connect():
    """Connect using a named entry in Snowflake's connections.toml, never a value in code."""
    import snowflake.connector

    name = os.getenv("CAPSTONE_CONNECTION", "capstone")
    # Windows folders mounted into Docker always look writable by others, so containers skip this check.
    skip = os.getenv("CAPSTONE_SKIP_CONFIG_PERMISSIONS_CHECK") == "1"
    return snowflake.connector.connect(
        connection_name=name, unsafe_skip_config_file_permissions_check=skip
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Load dispatch price files into Snowflake.")
    parser.add_argument("--start", type=date.fromisoformat, help="default: three years ago")
    parser.add_argument("--end", type=date.fromisoformat, help="default: yesterday in NZ")
    parser.add_argument("--recheck", action="store_true", help="reload files that have changed")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("snowflake").setLevel(logging.WARNING)

    end = args.end or latest_day()
    start = args.start or history_start(end)
    if start > end:
        parser.error("--start must not be after --end")
    with connect() as conn:
        print(load_range(conn, start, end, recheck=args.recheck))


if __name__ == "__main__":
    main()
