# Loading the electricity prices

The loader copies the Electricity Authority's [daily dispatch price files](https://www.emi.ea.govt.nz/Wholesale/Datasets/DispatchAndPricing/DispatchEnergyPrices) into Snowflake. The files are public and need no API key. It downloads them from the Authority's file store, `emidatasets.blob.core.windows.net`, which serves the same files as the website and is reachable when the website is slow. Airflow runs the loader, and the same code also runs from the command line.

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

   If the key has a passphrase, add `private_key_file_pwd = "<passphrase>"`.

   On Windows, the file goes in `C:\Users\<you>\.snowflake\`, and `chmod` does not exist. Limit the file to your account instead:

   ```powershell
   icacls "$HOME\.snowflake\connections.toml" /inheritance:r /grant:r "${env:USERNAME}:(R,W)"
   ```

   If you keep the file somewhere else, set `SNOWFLAKE_HOME` to its folder in every terminal that runs the loader, agent or app.

## Load one month first

```
python -m ingest.prices --start 2026-07-01 --end 2026-07-31
```

Run [`sql/checks.sql`](../sql/checks.sql). Expect 30 loaded files and 2,053,362 distinct prices, which already passes the one-million-row requirement. Check the time taken and the credits used before loading the rest.

## Load 2026 to date

This project loaded every day from 1 January 2026 to the newest file: 361 files and 24.4 million prices. The replay of 14 August 2024 downloads its own day, so it does not need 2024 in the table.

### With Airflow

Point Airflow at this repository's `airflow/dags` folder, unpause `price_backfill` and trigger it with `start` set to `2026-01-01` and `end` left blank. It runs one task per month, two at a time. Leaving both dates blank loads the last three years instead, roughly three times as many prices.

If you copy `price_ingest.py` to another DAGs folder instead, set `CAPSTONE_HOME` to the repository's path.

### Airflow in Docker with the Astro CLI

Keep the Astro project in its own folder, outside this repository, and leave the code where it is. The containers see the repository and your credentials through mounts:

1. Run `astro dev init` in an empty folder, and copy this repository's `requirements.txt` over the Astro project's one. Astro installs it into the image.
2. Make a secrets folder outside both, holding the key and a second `connections.toml`. Its `private_key_file` must be the path inside the container, `/usr/local/airflow/snowflake/<key file>`.
3. Add `docker-compose.override.yml` to the Astro project. Use your own paths on the left:

   ```yaml
   x-capstone-volumes: &capstone-volumes
     volumes:
       - <repository path>:/usr/local/airflow/capstone
       - <secrets folder path>:/usr/local/airflow/snowflake:ro

   services:
     scheduler: *capstone-volumes
     dag-processor: *capstone-volumes
     api-server: *capstone-volumes
     triggerer: *capstone-volumes
   ```

   These are the Airflow 3 service names. Airflow 2 has `webserver` instead of `dag-processor` and `api-server`. `docker ps` shows the names in use. On Windows, write paths with forward slashes, such as `C:/Users/you/capstone-secrets`.

4. Add to the Astro project's `.env`:

   ```
   AIRFLOW__CORE__DAGS_FOLDER=/usr/local/airflow/capstone/airflow/dags
   SNOWFLAKE_HOME=/usr/local/airflow/snowflake
   ```

5. Run `astro dev start`, then `astro dev run dags list`. It should list `price_backfill`, `price_daily` and `report_weekly`.

Code changes in the repository reach the containers at once. After changing `requirements.txt`, copy it again and run `astro dev restart`.

On Windows, files mounted into Docker always look writable by others, and the connector refuses to read `connections.toml`. Set `CAPSTONE_SKIP_CONFIG_PERMISSIONS_CHECK=1` in the Astro project's `.env` to skip that check. The mount above is read-only.

### Without Airflow

This does the same work:

```
python -m ingest.prices --start 2026-01-01
```

Leave out `--start` to load the last three years.

Then, however you loaded the history, unpause `price_daily` in Airflow. It runs at 8:00 am New Zealand time, loads the newest file, and reloads any file from the last seven days that the Authority has revised.

## Checking prices with dbt in Airflow

After loading, `price_daily` and `price_backfill` run `dbt build` on the price models, so the app and agent see the new files. It leaves out the live models, which belong to replays, and the report models, which get their own dbt run after `report_weekly`. A failed dbt test fails the task and is not retried.

dbt runs in its own Python environment inside the container, because its packages can clash with Airflow's. With the Astro CLI, add this line to the Astro project's `Dockerfile`, below `FROM`:

```dockerfile
RUN python -m venv dbt_venv && dbt_venv/bin/pip install --no-cache-dir dbt-core dbt-snowflake
```

Put a `profiles.yml` next to `connections.toml` in the mounted secrets folder. It is the profile from [Run dbt](dbt.md), with the key's path inside the container, and the passphrase if the key has one. Then add these to the Astro project's `.env` and run `astro dev restart`:

```
CAPSTONE_DBT=/usr/local/airflow/dbt_venv/bin/dbt
DBT_PROFILES_DIR=/usr/local/airflow/snowflake
```

Check it from inside the container with `astro dev bash`, then `/usr/local/airflow/dbt_venv/bin/dbt debug --project-dir /usr/local/airflow/capstone/dbt`.

Use the same dbt version as on your computer, so both behave the same. To pin it, write `"dbt-core==<version>"` in the `Dockerfile` line.

## Stopping and repeating

- A month's rows and its file log are saved in one transaction. If a run stops, run it again: finished files are skipped.
- A load is cancelled if a file is not a price file, has missing columns, or its row count in Snowflake differs from the download.
- `--recheck` reloads files that have changed at the source.

## Known gaps

- 11 July 2026 is left out on purpose, and so is 14 August 2024 if you load that far back. The demo replays them as live events.
- If you load before 2026: the source has no files for 11 September to 2 October 2025 (22 days). They are logged as `MISSING` and tried again on every run.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

The tests need no Snowflake account. They replace Snowflake's `PUT`, `COPY` and `REMOVE` commands with stand-ins, so the one-month load above is the first real test of those three.
