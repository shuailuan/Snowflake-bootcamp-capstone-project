"""Check new live prices with dbt, then let the agent act. Run beside ingest.replay.

python -m agent.loop
"""

import argparse
import logging
import shutil
import subprocess
import time
from pathlib import Path

from agent import decide
from ingest.prices import SCHEMA, connect

log = logging.getLogger(__name__)
DBT_PROJECT = Path(__file__).resolve().parents[1] / "dbt"


def checks_pass(dbt: str) -> bool:
    """Build and test the live models. The agent may only run if everything passes."""
    command = [dbt, "build", "--project-dir", str(DBT_PROJECT), "--select", "tag:live"]
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        log.error("dbt checks failed, so the agent did not run.\n%s", result.stdout[-3000:])
    return result.returncode == 0


def newest_event(cur) -> tuple | None:
    cur.execute(
        f"SELECT REPLAY_ID, EVENT_NUMBER FROM {SCHEMA}.PRICE_EVENTS "
        "ORDER BY EMITTED_AT DESC LIMIT 1"
    )
    return cur.fetchone()


def main() -> None:
    parser = argparse.ArgumentParser(description="Check live prices and run the agent.")
    parser.add_argument("--dbt", default="dbt", help="path to dbt, if in another environment")
    parser.add_argument("--seconds", type=float, default=5, help="pause between looks")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("snowflake").setLevel(logging.WARNING)
    if not shutil.which(args.dbt):
        parser.error(f"cannot find dbt at '{args.dbt}'")

    handled = None
    log.info("Waiting for events. Press Ctrl+C to stop.")
    with connect() as conn:
        while True:
            with conn.cursor() as cur:
                newest = newest_event(cur)
            if newest and newest != handled:
                if checks_pass(args.dbt):
                    decide.run(conn)
                handled = newest
            time.sleep(args.seconds)


if __name__ == "__main__":
    main()
