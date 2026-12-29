# Cleaning and checking the prices with dbt Core

dbt reads `DISPATCH_PRICES` and builds the tables that the agent and app will use.

| Model | One row per | Purpose |
|---|---|---|
| `stg_dispatch_prices` | raw row | Converts text to dates, times and numbers |
| `int_prices_checked` | raw row | Applies the rules; keeps every row and why it failed |
| `fct_dispatch_prices` | grid point and publish time | Valid prices only |
| `quarantine_prices` | rejected row | Original values and the rule each one broke |
| `int_watched_prices` | grid point and publish time | Prices at the simulated sites and two reference points |
| `fct_price_spikes` | grid point and spike | Start, duration, peak, average, national or local |
| `dim_sites` | simulated site | Generator, tank and diesel cost |
| `fct_site_decision_inputs` | site and spike | Grid price against diesel cost, in hindsight |

The report models are described in [Load reports](reports.md). The live models, `int_events_checked`, `fct_live_prices`, `fct_live_site_status` and `quarantine_events`, check replayed prices for the agent and are tagged `live`.

## Set up

Install dbt in its own Python environment, because its packages can clash with Airflow's:

```
pip install dbt-core dbt-snowflake
```

The project needs dbt 1.8 or later, and was run on 1.12 and 2.0. Add this profile to `~/.dbt/profiles.yml`, outside the repository:

```yaml
electricity_spikes:
  target: dev
  outputs:
    dev:
      type: snowflake
      account: <your account identifier>
      user: <your user>
      private_key_path: <full path to your .p8 key>
      private_key_passphrase: <passphrase, if the key has one; otherwise delete this line>
      role: <the role that ran setup.sql>
      warehouse: <your warehouse>
      database: BOOTCAMP
      schema: STUDENT_YIMU_CAPSTONE_ANALYTICS
      threads: 4
```

dbt creates the `STUDENT_YIMU_CAPSTONE_ANALYTICS` schema on its first run.

Keep each model's file name as it is. dbt names each table after its file, and the app and agent look for these names.

## Run

Load at least one month of prices first ([steps](ingestion.md)). Then:

```
dbt debug --project-dir dbt
dbt build --project-dir dbt
```

`dbt build` loads the simulated sites, builds the models and runs the tests. Later runs only recheck files that are new or revised. It also parses and embeds any weekly reports that are loaded; to leave those out, add `--exclude stg_report_pages+`.

Volume proof, for the submission:

```sql
-- One row per grid point and publish time
SELECT COUNT(*), COUNT(DISTINCT grid_point, published_at)
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_DISPATCH_PRICES;
```

## Rules

- **Key:** grid point plus publish time is unique and never null.
- **Price:** a number from -1,000 to 50,000. Real prices reached NZ$22,071 on 27 July 2026, so a high price is not treated as an error.
- **Trading period:** must exist on that date. Daylight-saving days have 46 or 50 periods instead of 48.
- **Nothing lost:** every raw row is either valid or in quarantine.

A unit test, `bad_records_are_rejected_with_a_reason`, feeds in examples of bad records and checks the result.

Prices published more than two minutes before their period starts are kept but marked `is_forecast_price`. They appear to be the forecast the Authority uses when it has no dispatch price. Spikes ignore them.

## Settings to review

In `dbt/dbt_project.yml`:

- `spike_price`: NZ$300 per MWh. This is a starting choice, not an official limit.
- `diesel_price_per_litre`: NZ$2.00, a placeholder.

In `dbt/seeds/simulated_sites.csv`, the grid points are real, one in each named area, so their prices are real. The site names, power needs, generators, tanks and fuel levels are invented, and so is the fuel use of 0.27 litres per kWh.
