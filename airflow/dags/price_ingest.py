"""Airflow jobs that run the loader in ingest/prices.py.

price_backfill  run by hand; loads the last three years, one task per month
price_daily     runs each morning; loads new files and any the source has revised
"""

import os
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
sys.path.insert(0, os.getenv("CAPSTONE_HOME") or str(Path(__file__).resolve().parents[2]))

from ingest import prices

NZ = pendulum.timezone("Pacific/Auckland")
DEFAULT_ARGS = {"retries": 3, "retry_delay": timedelta(minutes=2)}
OPTIONAL_DATE = {"type": ["null", "string"], "format": "date"}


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

    load_month.expand(month=list_months())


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

    load_last_week()


price_backfill()
price_daily()
