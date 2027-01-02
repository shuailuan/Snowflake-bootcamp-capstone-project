# Electricity price spike agent

A Snowflake, dbt and Airflow project for the DataExpert Snowflake bootcamp capstone. It watches New Zealand wholesale electricity prices. When a price spikes, an agent decides whether a site should run its backup diesel generator, and asks a person to approve.

Prices and market reports are real, from the [Electricity Authority](https://www.ea.govt.nz/data-and-insights/). The sites, generators and fuel tanks are simulated.

## Architecture

```mermaid
flowchart TD
    prices["Daily price files<br/>(CSV)"]
    reports["Weekly market reports<br/>(PDF)"]
    past["One past day<br/>of prices"]
    raw[("Source tables<br/>and files")]
    checks{"dbt models<br/>and tests"}
    good[("Checked prices, spikes<br/>and report passages")]
    bad[("Quarantine")]
    agent["Agent: fixed rules,<br/>then a language model"]
    log[("Decisions, requests<br/>and refuel tasks")]
    app["Streamlit app"]
    person(["Person"])

    prices -->|"Airflow, daily"| raw
    reports -->|"Airflow, weekly"| raw
    past -->|"replayed as live"| raw
    raw --> checks
    checks -->|"passes"| good
    checks -->|"fails, with a reason"| bad
    good -->|"only if every live test passes"| agent
    agent --> log
    good --> app
    bad --> app
    log <-->|"history and approvals"| app
    app <-->|"approve or reject"| person
```

Cylinders are Snowflake tables. The files come from the Electricity Authority.

## What works today

| Part | Folder | Guide |
|---|---|---|
| Prices for 2026 to date, loaded by Airflow | `ingest/`, `airflow/` | [Load prices](docs/ingestion.md) |
| Cleaning, tests, quarantine and spikes in dbt | `dbt/` | [Run dbt](docs/dbt.md) |
| Weekly PDF reports, parsed and embedded | `ingest/`, `dbt/models/reports/` | [Load reports](docs/reports.md) |
| Live replay and the agent | `ingest/`, `dbt/models/live/`, `agent/` | [Run the agent](docs/agent.md) |
| Streamlit app: live prices, approvals and history | `app/` | [Run the app](docs/app.md) |

## Start here

You need:

- Python 3.11 or later, and dbt 1.8 or later with the Snowflake adapter. Airflow is optional for a first run.
- A Snowflake user that signs in with a key pair, and a role that can create schemas in the `BOOTCAMP` database.
- Access to Snowflake Cortex AI for that role: `AI_PARSE_DOCUMENT` and `AI_EMBED` for the reports, and `AI_COMPLETE` with `claude-sonnet-4-5` for the agent.

The database and schema names (`BOOTCAMP`, `STUDENT_YIMU_CAPSTONE`, `STUDENT_YIMU_CAPSTONE_AGENT` and `STUDENT_YIMU_CAPSTONE_ANALYTICS`) are this project's own. To run it in another account, use a role that can create them, or replace them throughout.

1. Follow the setup in [Load prices](docs/ingestion.md), then load July 2026.
2. Build and test the price models with [dbt](docs/dbt.md).
3. Load the [weekly reports](docs/reports.md).
4. Replay a spike and [run the agent](docs/agent.md).
5. Open the [app](docs/app.md). It also works before the other steps are done.

Keep credentials out of this repository. The guides use settings files in your home folder.

## Submission evidence

- [Evidence](docs/evidence.md): the million-row query and result, dbt test results, what happens when a quality check fails, a sample agent action, measured latency, and one extracted field traced to its source file.
- [Demo script](docs/demo.md): the steps the demo follows.
- Demo video: add the link here.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

The tests need no Snowflake account. They run the project's SQL against a local stand-in.
