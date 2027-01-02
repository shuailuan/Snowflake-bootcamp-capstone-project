"""Airflow job that loads new weekly reports, then builds the report models with dbt.

Run by hand once with initial set to true.
"""

import logging
import os
import subprocess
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
REPO = Path(os.getenv("CAPSTONE_HOME") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(REPO))

from ingest import prices, reports

log = logging.getLogger(__name__)
NZ = pendulum.timezone("Pacific/Auckland")
# dbt lives in its own Python environment, because its packages can clash with Airflow's.
DBT = os.getenv("CAPSTONE_DBT", "dbt")
# The report models, which price_daily leaves out. Live models belong to replays.
DBT_BUILD = ["build", "--select", "stg_report_pages+", "--exclude", "tag:live"]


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

    # Parsing PDFs is charged per page, so skip dbt in weeks with nothing new.
    @task.short_circuit
    def any_new(saved: int) -> bool:
        log.info("%s new or changed reports saved", saved)
        return saved > 0

    # A failed dbt test means bad data, so it is not retried.
    @task(retries=0)
    def build_reports() -> None:
        """Build and test the report models, so the app and agent see the reports just loaded."""
        command = [DBT, *DBT_BUILD, "--project-dir", str(REPO / "dbt")]
        result = subprocess.run(command, check=False, capture_output=True, text=True)
        log.info("%s", result.stdout[-10000:])
        if result.returncode != 0:
            # dbt prints its errors with the rest of its output, not on stderr.
            raise RuntimeError(f"dbt build failed:\n{(result.stdout + result.stderr)[-3000:]}")

    any_new(load()) >> build_reports()


report_weekly()
