"""Airflow job that loads new weekly reports, run by hand once with initial set to true."""

import os
import sys
from datetime import timedelta
from pathlib import Path

import pendulum

try:
    from airflow.sdk import Param, dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task
    from airflow.models.param import Param

# The repository root. Set CAPSTONE_HOME if this file is copied to another DAGs folder.
sys.path.insert(0, os.getenv("CAPSTONE_HOME") or str(Path(__file__).resolve().parents[2]))

from ingest import prices, reports

NZ = pendulum.timezone("Pacific/Auckland")


@dag(
    # Reports have appeared by Thursday morning. A late one is picked up the next week.
    schedule="0 12 * * 4",
    start_date=pendulum.datetime(2026, 12, 1, tz=NZ),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 3, "retry_delay": timedelta(minutes=5)},
    params={"initial": Param(False, type="boolean", description="Also load pre-replay reports")},
    tags=["capstone"],
)
def report_weekly():
    @task
    def load(params=None) -> int:
        with prices.connect() as conn:
            return reports.load_reports(conn, params["initial"])

    load()


report_weekly()
