"""Airflow jobs that run the loader in ingest/prices.py, then check the prices with dbt.

price_backfill  run by hand; loads the last three years, one task per month
price_daily     runs each morning; loads new files and any the source has revised
"""

import logging
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pendulum

try:
    from airflow.sdk import Param, dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task
    from airflow.models.param import Param

# The repository root. Set CAPSTONE_HOME if this file is copied to another DAGs folder.
REPO = Path(os.getenv("CAPSTONE_HOME") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(REPO))

from ingest import prices

log = logging.getLogger(__name__)
NZ = pendulum.timezone("Pacific/Auckland")
DEFAULT_ARGS = {"retries": 3, "retry_delay": timedelta(minutes=2)}
OPTIONAL_DATE = {"type": ["null", "string"], "format": "date"}
# dbt lives in its own Python environment, because its packages can clash with Airflow's.
DBT = os.getenv("CAPSTONE_DBT", "dbt")
# Live models belong to replays. Report models parse PDFs, which is charged per page, and
# report_weekly is followed by its own dbt run.
DBT_BUILD = ["build", "--exclude", "tag:live", "stg_report_pages+"]


def check_prices() -> None:
    """Build and test the price models, so the app and agent see the files just loaded."""
    command = [DBT, *DBT_BUILD, "--project-dir", str(REPO / "dbt")]
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    log.info("%s", result.stdout[-10000:])
    if result.returncode != 0:
        # dbt prints its errors with the rest of its output, not on stderr.
        raise RuntimeError(f"dbt build failed:\n{(result.stdout + result.stderr)[-3000:]}")


@dag(
    schedule=None,
    start_date=pendulum.datetime(2026, 12, 1, tz=NZ),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    params={
        "start": Param(None, description="Blank: three years before the end", **OPTIONAL_DATE),
        "end": Param(None, description="Blank: yesterday in New Zealand", **OPTIONAL_DATE),
    },
    tags=["capstone"],
)
def price_backfill():
    @task
    def list_months(params=None) -> list[dict]:
        end = date.fromisoformat(params["end"]) if params["end"] else prices.latest_day()
        start = (
            date.fromisoformat(params["start"]) if params["start"] else prices.history_start(end)
        )
        if start > end:
            raise ValueError("start must not be after end")
        return [
            {"start": first.isoformat(), "end": last.isoformat()}
            for first, last in prices.month_ranges(start, end)
        ]

    @task(max_active_tis_per_dag=2)
    def load_month(month: dict) -> dict:
        with prices.connect() as conn:
            return prices.load_range(
                conn, date.fromisoformat(month["start"]), date.fromisoformat(month["end"])
            )

    load_month.expand(month=list_months()) >> task(check_prices, retries=0)()


@dag(
    schedule="0 8 * * *",
    start_date=pendulum.datetime(2026, 12, 1, tz=NZ),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["capstone"],
)
def price_daily():
    @task
    def load_last_week() -> dict:
        end = prices.latest_day()
        with prices.connect() as conn:
            return prices.load_range(conn, end - timedelta(days=6), end, recheck=True)

    # A failed dbt test means bad data, so it is not retried.
    load_last_week() >> task(check_prices, retries=0)()


price_backfill()
price_daily()
