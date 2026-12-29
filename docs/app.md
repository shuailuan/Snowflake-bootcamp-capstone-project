# Running the app

The Streamlit app reads Snowflake through the same `capstone` connection as the loader, so set `SNOWFLAKE_HOME` here too if your `connections.toml` is not in the default place. It opens at any stage: a page whose tables are missing says which command to run.

## Run

In the repository's Python environment:

```
pip install -r app/requirements.txt
streamlit run app/streamlit_app.py
```

Run both from the repository's main folder. The app opens at http://localhost:8501, and only your own computer can reach it, because it can approve requests. Press Ctrl+C in the terminal to stop it.

Run `sql/setup.sql` again if you ran it before the app was added. It creates one new table, `APP_EVENT_VIEWS`, and keeps existing data.

## Pages

| Page | Shows | Needs |
|---|---|---|
| Overview | Row count, last refresh, state of each step, rejected records | Loaded prices; dbt for rejected records |
| Live prices | The newest checked price at each site, a chart of recent prices, and recent spikes | Loaded prices and dbt |
| Live replay | Prices and spikes as they arrive, measured delay | dbt, `agent.loop` and a replay |
| Approvals | Generator requests to approve or reject | dbt and the agent |
| Agent history | Each decision with its evidence, action, outcome and review | dbt and the agent |
| Past spikes | Spikes at each site, and figures from the weekly reports | dbt; reports for the second table |

Approving a request records your answer in `GENERATOR_REQUESTS`. It does not start any equipment.

The Authority publishes one price file a day, so Live prices shows the end of the last full day, not this minute. It shows only prices dbt has checked. `price_daily` runs dbt after each load; if it has not, the page says a newer day is waiting. Press **Refresh** to read again. The page does not refresh by itself, so the warehouse can suspend.

## How the delay is measured

The target is 95% of updates on the Live replay page within three minutes of being sent.

- `ingest/replay.py` stamps each update with `EMITTED_AT` when it sends it.
- The page looks for checked updates every five seconds. Once one is on the page, the app saves the time in `APP_EVENT_VIEWS`.
- The delay is the difference, so it includes the dbt checks. It leaves out the moment the browser takes to draw.
- Only updates sent while the page is open are timed. One that has not appeared after three minutes counts as a miss.

Run the replay and the app on the same computer, so both times come from the same clock. Open the Live replay page before you start the replay.

Refreshing keeps your Snowflake warehouse running. It stops by itself after 15 minutes without a new price.
