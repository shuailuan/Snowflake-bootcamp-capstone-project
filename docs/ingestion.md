# Loading three years of electricity prices

The loader copies the Electricity Authority's [daily dispatch price files](https://www.emi.ea.govt.nz/Wholesale/Datasets/DispatchAndPricing/DispatchEnergyPrices) into Snowflake. The files are public and need no API key. Airflow runs the loader, and the same code also runs from the command line.

```
daily CSV files -> ingest/prices.py -> Snowflake stage -> DISPATCH_PRICES
                                                       -> PRICE_FILE_LOADS (one row per file)
```

## Set up

1. Run [`sql/setup.sql`](../sql/setup.sql) in a Snowflake worksheet. It creates two schemas in the `BOOTCAMP` database: `STUDENT_YIMU_CAPSTONE` for source data and `STUDENT_YIMU_CAPSTONE_AGENT` for the agent. dbt adds a third, `STUDENT_YIMU_CAPSTONE_ANALYTICS`.
2. Install the packages, in the same Python environment as Airflow:

   ```
   pip install -r requirements.txt
   ```

3. Add a connection named `capstone` to `~/.snowflake/connections.toml` on your laptop. Key-pair sign-in works without a prompt, so Airflow can use it. Snowflake's guide covers [creating the key](https://docs.snowflake.com/en/user-guide/key-pair-auth).

   ```toml
   [capstone]
   account = "<your account identifier>"
   user = "<your user>"
   authenticator = "SNOWFLAKE_JWT"
   private_key_file = "<full path to your .p8 key>"
   warehouse = "<your warehouse>"
   role = "<the role that ran setup.sql>"
   ```

   Run `chmod 600 ~/.snowflake/connections.toml`. Keep this file and the key out of the repository.

## Load one month first

```
python -m ingest.prices --start 2026-07-01 --end 2026-07-31
```

Run [`sql/checks.sql`](../sql/checks.sql). Expect 30 loaded files and 2,053,362 distinct prices, which already passes the one-million-row requirement. Check the time taken and the credits used before loading the rest.

## Load three years

**With Airflow:** point Airflow at this repository's `airflow/dags` folder, unpause `price_backfill` and trigger it. Leave both dates blank for the last three years. It runs one task per month, two at a time.

If you copy `price_ingest.py` to another DAGs folder instead, set `CAPSTONE_HOME` to the repository's path. If Airflow runs in Docker, the container also needs the repository, the packages, `connections.toml` and the key.

On Windows, files mounted into Docker always look writable by others, and the connector refuses to read `connections.toml`. Set `CAPSTONE_SKIP_CONFIG_PERMISSIONS_CHECK=1` in the container's environment to skip that check. Mount the folder read-only.

**Without Airflow:** this does the same work.

```
python -m ingest.prices
```

Then unpause `price_daily`. It runs at 8:00 am New Zealand time, loads the newest file, and reloads any file from the last seven days that the Authority has revised.

## Checking prices with dbt in Airflow

After loading, `price_daily` and `price_backfill` run `dbt build` on the price models, so the app and agent see the new files. It leaves out the live models, which belong to replays, and the report models, which get their own dbt run after `report_weekly`. A failed dbt test fails the task and is not retried.

dbt runs in its own Python environment inside the container, because its packages can clash with Airflow's. With the Astro CLI, add this line to the Astro project's `Dockerfile`, below `FROM`:

```dockerfile
RUN python -m venv dbt_venv && dbt_venv/bin/pip install --no-cache-dir dbt-core dbt-snowflake
```

Put a `profiles.yml` next to `connections.toml` in the mounted secrets folder. It is the profile from [Run dbt](dbt.md), with the key's path inside the container. Then add these to the Astro project's `.env`:

```
CAPSTONE_DBT=/usr/local/airflow/dbt_venv/bin/dbt
DBT_PROFILES_DIR=/usr/local/airflow/snowflake
```

Use the same dbt version as on your computer. Versions can name tables differently, and a second set of tables would hide the first.

## Stopping and repeating

- A month's rows and its file log are saved in one transaction. If a run stops, run it again: finished files are skipped.
- A load is cancelled if a file is not a price file, has missing columns, or its row count in Snowflake differs from the download.
- `--recheck` reloads files that have changed at the source.

## Known gaps

- The source has no files for 11 September to 2 October 2025 (22 days). They are logged as `MISSING` and tried again on every run.
- 14 August 2024 and 11 July 2026 are left out on purpose. The demo replays them as live events.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

The tests need no Snowflake account. They replace Snowflake's `PUT`, `COPY` and `REMOVE` commands with stand-ins, so the one-month load above is the first real test of those three.
