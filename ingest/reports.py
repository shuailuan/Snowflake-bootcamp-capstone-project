"""Load the Electricity Authority's weekly trading conduct reports into Snowflake.

    python -m ingest.reports            the newest reports, for the weekly job
    python -m ingest.reports --initial  also the reports that came before each replay day

Each report is stored with AVAILABLE_AT, the time it could first be read. The date on
the cover is up to two days too early, which would let a replay see the future.
"""

import argparse
import hashlib
import io
import logging
import re
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from ingest.prices import REPLAY_DATES, SCHEMA, connect, http_session

log = logging.getLogger(__name__)

PAGE_URL = "https://www.ea.govt.nz/data-and-insights/trading-conduct-reports/"
WEEKLY_PDF = re.compile(r"^/documents/\d+/trading_conduct.*\.pdf$", re.IGNORECASE)
# Older reports are only published in ZIP files. This one covers the 2024 replay day.
ZIP_URL = "https://www.ea.govt.nz/documents/7112/2024_Trading_conduct_reports_July-December.zip"
REPORTS_PER_SET = 4


@dataclass(frozen=True)
class Report:
    file_name: str
    url: str
    available_at: datetime
    basis: str
    content: bytes


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs).get("href") or "")


def weekly_links(html: str) -> list[str]:
    """Weekly report addresses, newest first as on the page."""
    parser = LinkParser()
    parser.feed(html)
    links = [urljoin(PAGE_URL, x) for x in dict.fromkeys(parser.links) if WEEKLY_PDF.match(x)]
    if not links:
        raise ValueError("No weekly reports found. The page layout may have changed.")
    return links


def fetch_report(session, url: str) -> Report:
    response = session.get(url, timeout=60)
    response.raise_for_status()
    if not response.content.startswith(b"%PDF"):
        raise ValueError(f"{url} is not a PDF")
    available_at = parsedate_to_datetime(response.headers["Last-Modified"])
    number, name = url.split("/")[-2:]
    return Report(f"{number}_{name}", url, available_at, "website file date", response.content)


def zip_reports(session, url: str) -> list[Report]:
    response = session.get(url, timeout=120)
    response.raise_for_status()
    number = url.split("/")[-2]
    reports = []
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        for entry in archive.infolist():
            if not entry.filename.lower().endswith(".pdf"):
                continue
            content = archive.read(entry)
            info = PdfReader(io.BytesIO(content)).metadata
            created = info.modification_date or info.creation_date
            name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(entry.filename).name)
            reports.append(Report(f"{number}_{name}", url, created, "PDF creation time", content))
    return reports


def available_before(reports: list[Report], day: date) -> list[Report]:
    """The last few reports that could be read before a replay day began."""
    start = datetime.combine(day, time(), ZoneInfo("Pacific/Auckland"))
    earlier = [r for r in reports if r.available_at < start]
    return sorted(earlier, key=lambda r: r.available_at)[-REPORTS_PER_SET:]


def collect(session, initial: bool) -> list[Report]:
    page = session.get(PAGE_URL, timeout=60)
    page.raise_for_status()
    links = weekly_links(page.text)
    if not initial:
        links = links[:REPORTS_PER_SET]
    else:
        # Enough of the page to reach back past the 2026 replay day.
        links = links[:40]
    with ThreadPoolExecutor(4) as pool:
        reports = list(pool.map(lambda url: fetch_report(session, url), links))
    if not initial:
        return reports
    archived = zip_reports(session, ZIP_URL)
    chosen = reports[:REPORTS_PER_SET]
    for day in sorted(REPLAY_DATES):
        chosen += available_before(archived if day.year == 2024 else reports, day)
    return list({r.file_name: r for r in chosen}.values())


def save(conn, reports: list[Report]) -> int:
    """Upload reports that are new or changed. Returns how many were saved."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT REPORT_FILE, SHA256 FROM {SCHEMA}.REPORTS")
        known = dict(cur.fetchall())
        new = [r for r in reports if known.get(r.file_name) != sha256(r)]
        for report in new:
            with tempfile.TemporaryDirectory(prefix="reports_") as tmp:
                path = Path(tmp) / report.file_name
                path.write_bytes(report.content)
                cur.execute(
                    f"PUT 'file://{path.as_posix()}' @{SCHEMA}.REPORT_FILES "
                    "AUTO_COMPRESS = FALSE OVERWRITE = TRUE"
                )
            cur.execute("BEGIN")
            cur.execute(f"DELETE FROM {SCHEMA}.REPORTS WHERE REPORT_FILE = %s", (report.file_name,))
            cur.execute(
                f"INSERT INTO {SCHEMA}.REPORTS "
                "(REPORT_FILE, SOURCE_URL, AVAILABLE_AT, AVAILABLE_AT_BASIS, SHA256, LOADED_AT) "
                "SELECT %s, %s, %s::TIMESTAMP_NTZ, %s, %s, CURRENT_TIMESTAMP()",
                (
                    report.file_name,
                    report.url,
                    report.available_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S"),
                    report.basis,
                    sha256(report),
                ),
            )
            cur.execute("COMMIT")
            log.info("Saved %s, available %s", report.file_name, report.available_at)
    return len(new)


def sha256(report: Report) -> str:
    return hashlib.sha256(report.content).hexdigest()


def load_reports(conn, initial: bool = False) -> int:
    with http_session() as session:
        reports = collect(session, initial)
    return save(conn, reports)


def main() -> None:
    parser = argparse.ArgumentParser(description="Load weekly reports into Snowflake.")
    parser.add_argument("--initial", action="store_true", help="also load pre-replay reports")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("snowflake").setLevel(logging.WARNING)
    with connect() as conn:
        print(f"{load_reports(conn, args.initial)} new or changed reports saved")


if __name__ == "__main__":
    main()
