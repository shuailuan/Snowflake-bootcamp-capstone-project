# Electricity price spike agent

A Snowflake, dbt and Airflow project for the DataExpert Snowflake bootcamp capstone. It watches New Zealand wholesale electricity prices. When a price spikes, an agent will decide whether a site should run its backup diesel generator, and ask a person to approve.

Prices and market reports are real, from the [Electricity Authority](https://www.ea.govt.nz/data-and-insights/). The sites, generators and fuel tanks are simulated.

## What works today

| Part | Folder | Guide |
|---|---|---|
| Three years of prices, loaded by Airflow | `ingest/`, `airflow/` | [Load prices](docs/ingestion.md) |
| Cleaning, tests, quarantine and spikes in dbt | `dbt/` | [Run dbt](docs/dbt.md) |
| Weekly PDF reports, parsed and embedded | `ingest/`, `dbt/models/reports/` | [Load reports](docs/reports.md) |

Still to build: the live replay, the agent and the Streamlit app.

## Start here

You need Python 3.11 or later, a Snowflake account and dbt Core. Airflow is optional for a first run.

1. Follow the setup in [Load prices](docs/ingestion.md), then load July 2026.
2. Build and test the price models with [dbt](docs/dbt.md).
3. Load the [weekly reports](docs/reports.md).

Keep credentials out of this repository. Both guides use settings files in your home folder.

## Tests

```
pip install -r requirements-dev.txt
pytest
```
