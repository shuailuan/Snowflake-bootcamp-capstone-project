# Demo script

A run-through for a recorded demo of about 8 minutes. It shows the app and the chosen data route, **new events arriving with their measured latency**, and ends with an optional trace of one extracted field back to its source PDF. Each step lists what to do, what to say, and what should be on screen.

All commands run from the repository's main folder, with its Python environment active. The figures in [evidence.md](evidence.md) are what to expect.

## Before recording

1. Check that the latest daily prices are checked. In a worksheet, `SELECT MAX(TRADING_DATE) FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_DISPATCH_PRICES;` should return yesterday in New Zealand. If not, run `dbt build --project-dir dbt --exclude tag:live stg_report_pages+`.
2. Check that the agent can reach its model: `SELECT AI_COMPLETE('claude-sonnet-4-5', 'Reply with OK.');`
3. **Terminal 1**, start the agent, and leave it running:

   ```
   python -m agent.loop
   ```

   It should print `Waiting for events. Press Ctrl+C to stop.`

4. **Terminal 2**, start the app:

   ```
   streamlit run app/streamlit_app.py
   ```

5. Open http://localhost:8501 and the **Live replay** page. Leave **Refresh every 5 seconds** on. Only updates sent while this page is open are timed, so open it before the replay starts.
6. Have **Terminal 3** ready for the replay command. Optionally, have Airflow open at http://localhost:8080 to show the three DAGs.

## 1. Overview (about 1 minute)

**Do:** open **Overview**.

**Say:** "The project watches New Zealand wholesale electricity prices. Airflow loads the Electricity Authority's daily files into Snowflake, dbt checks them, and an agent decides whether a site should ask to run its backup diesel generator. The prices and reports are real; the sites and generators are simulated."

**Show:**

- **Distinct prices**: over 24 million, the million-row requirement.
- **Pipeline steps**: every step **Ready**.
- **Rejected records**: the bad replay records from earlier runs.

Optionally switch to Airflow and show `price_daily` with its two tasks, `load_last_week` then `check_prices`.

## 2. Live prices (about 30 seconds)

**Do:** open **Live prices**.

**Say:** "This is the newest checked day. The Authority publishes one file a day, so it is the end of yesterday, not this minute. The dashed lines are the spike price and the diesel cost."

## 3. Start the replay (about 30 seconds)

**Do:** in Terminal 3, run:

```
python -m ingest.replay --day 2024-08-14 --start 05:00 --end 06:00 --bad-records
```

**Say:** "This sends a real spike from 14 August 2024 as if it were happening now: one update every 30 seconds, each about 4 minutes of the real day. The third update carries three bad records on purpose."

## 4. New events arriving, and the latency (about 2 minutes)

**Do:** switch to **Live replay**, with **Newest replay** chosen.

**Say:** "Each update is checked by dbt before it appears. The page records when each one first shows up, so the delay includes the dbt checks."

**Show, as updates arrive:**

- **Updates shown**, for example "6 of 6 sent", and the price chart stepping forward.
- **Sites in a spike** rising as prices pass NZ$300.
- **Delay from sending to showing**: **Target ✓ Met**, **Within 3 minutes**, **Typical delay (median)** and **Longest delay**. Read them out: "The target is 95% within three minutes; the median is about 15 seconds." Then open **Delay for each update**.
- **Rejected records in this replay**, once the third update is in: the repeated price, the missing price and the NZ$9,999,999 price, each with its reason. "Bad records are kept with the rule they broke, and never reach the agent."

## 5. The agent acts (about 1 minute)

**Do:** watch Terminal 1. About two minutes into the replay, once the spike has lasted 10 minutes of replayed time, it prints one decision for each site.

**Say:** "Fixed rules come first: the price must beat the diesel cost, the spike must last 10 minutes, and there must be fuel. Then the language model reads the live figures and passages from the last two weekly reports published before that moment, and chooses between holding and the one action the rules allow."

## 6. Approve a request (about 1 minute)

**Do:** open **Approvals**. Enter your name in **Your name** and press **Approve** on one site.

**Say:** "The agent can only ask. A person decides here, and approving does not start any equipment."

**Show:** the reason, **Estimated saving per hour**, **Fuel hours left** and **Refuel task** for a site with little fuel, such as Hamilton or Wellington.

## 7. The decision and its evidence (about 1 minute)

**Do:** open **Agent history** and tick the decision you just approved.

**Say:** "Every decision is logged with its evidence and outcome in the same transaction as the action: the price, how long the spike had lasted, the fuel, and the report pages it cited."

**Show:** the cited report pages, the outcome, for example "refuel task created", and the review. The [evidence page](evidence.md#4-a-sample-agent-action) has an earlier example.

## 8. Optional: trace a field to its source file (about 1 minute)

**Do:** in a Snowflake worksheet, run the three queries from [evidence.md, section 6](evidence.md#6-tracing-an-extracted-field-to-its-source-file).

**Say:** "The agent relies on hydro storage. For the week of 7 to 13 July 2024, dbt read 67% from page 2 of this PDF. Here is page 2's text, saying 'around 67% of historical average', and here is the file on the stage."

## After recording

- Press Ctrl+C in Terminals 1 and 2.
- The new replay's latency is now in `APP_EVENT_VIEWS`. To add it to [evidence.md](evidence.md#5-measured-latency-for-new-events), run that section's query again.
- Put the video link in the README, under **Submission evidence**.

## If something goes wrong

| What you see | Cause and fix |
|---|---|
| Live replay says "N updates sent. Waiting for dbt to check them." | `agent.loop` is not running, or has stopped. Check Terminal 1 and start it again. It catches up on every update not yet checked. |
| Terminal 1 shows `dbt checks failed, so the agent did not run.` | A live test failed. Read the dbt output printed below it. |
| "Nothing timed" under the delay | The page was opened after the replay started. Keep the page open and start another replay. |
| No requests on Approvals | The spike has not lasted 10 minutes of replayed time yet. Wait for a few more updates. |
| A decision says "The model could not be reached." | `AI_COMPLETE` failed. Run the check in step 2 of "Before recording". |
