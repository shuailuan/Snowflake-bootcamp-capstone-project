# Submission evidence

Each section answers one part of the submission and gives the SQL that produced the result, so it can be checked again. Results were taken on 29 December 2026 unless a section says otherwise. Times are UTC unless marked as New Zealand time.

## 1. More than a million rows

One row is one grid point at one publish time. The count runs on the checked table that the agent and app use:

```sql
SELECT COUNT(*) AS total_rows,
       COUNT(DISTINCT GRID_POINT, PUBLISHED_AT) AS distinct_prices,
       MIN(TRADING_DATE) AS first_day,
       MAX(TRADING_DATE) AS last_day
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_DISPATCH_PRICES;
```

| total_rows | distinct_prices | first_day | last_day |
|---|---|---|---|
| 24,476,736 | 24,476,736 | 2026-01-01 | 2026-12-29 |

Every row is a distinct price, and the raw table, `STUDENT_YIMU_CAPSTONE.DISPATCH_PRICES`, holds the same 24,476,736 rows, so no row was lost in checking.

The screenshot was taken on 27 December, before two more daily files arrived, when the count was 24,269,604:

![Row count query and result](../Project%20Result%20Evidence/Count%20Rows.png)

## 2. dbt test results

`dbt build --project-dir dbt` builds every model and runs every test:

![dbt build: 43 of 43 succeeded](../Project%20Result%20Evidence/dbt%20build%20success.png)

`Finished 'build' successfully`. Processed: 16 models, 24 tests, 1 seed and 2 unit tests. Summary: 43 total, 43 success.

The tests check that:

- grid point and publish time are unique and never null (`assert_prices_unique`)
- every valid price is between -1,000 and 50,000, in a trading period that exists on that date (`assert_price_rules`)
- every raw row is either a valid price or in quarantine, so nothing is lost (`assert_every_row_accounted_for`)
- the same holds for replayed prices (`assert_live_prices_unique`, `assert_every_event_accounted_for`)
- bad records are rejected with the right reason (unit test `bad_records_are_rejected_with_a_reason`)
- figures are read from the reports with the page they came from, using wording from real reports (unit test `report_values_are_read_with_their_page`)
- key columns in the marts and report models are present and unique (`not_null` and `unique` tests in the model YAML files)

## 3. When a quality check fails

A record that breaks a rule is not deleted or loaded. It goes to a quarantine table with its original values and the rule it broke.

`python -m ingest.replay ... --bad-records` adds three bad rows to the third update of a replay: a repeated price, a missing price and a price of NZ$9,999,999. Each replay with that option should leave three rows in quarantine:

```sql
SELECT REPLAY_ID, REJECTION_REASON, POINT_OF_CONNECTION, PUBLISH_DATETIME, DOLLARS_PER_MEGAWATT_HOUR
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.QUARANTINE_EVENTS
ORDER BY EMITTED_AT DESC, ROW_NUMBER_IN_EVENT;
```

Summary by reason:

```sql
SELECT REJECTION_REASON, COUNT(*) AS records
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.QUARANTINE_EVENTS
GROUP BY REJECTION_REASON
ORDER BY REJECTION_REASON;
```

| rejection_reason | records |
|---|---|
| duplicate | 4 |
| missing_or_invalid_price | 4 |
| price_out_of_range | 4 |

That is three rows for each of the four replays run with `--bad-records`. None of the 24.5 million daily prices and none of the 12 reports was rejected. The app shows these rows under **Rejected records** on the Overview and Live replay pages.

When a dbt test fails, the work stops instead of passing bad data on:

- In a replay, `agent/loop.py` runs the live models and tests after each update. If any fails, it logs `dbt checks failed, so the agent did not run.` and the agent makes no decision for that update.
- In Airflow, the `check_prices` task in `price_daily` and `price_backfill` fails and is not retried.

## 4. A sample agent action

From the action log, the most recent decision that requested a generator and a refuel:

```sql
SELECT D.CREATED_AT, S.SITE_NAME, D.DECISION, D.DECIDED_BY, D.REASON, D.OUTCOME,
       PARSE_JSON(D.EVIDENCE):price::FLOAT AS price,
       PARSE_JSON(D.EVIDENCE):spike_minutes::FLOAT AS spike_minutes,
       PARSE_JSON(D.EVIDENCE):cited AS cited,
       R.STATUS, R.REVIEWED_BY, T.LITRES AS refuel_litres
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.DECISIONS D
JOIN BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.GENERATOR_REQUESTS R ON R.DECISION_ID = D.DECISION_ID
JOIN BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.REFUEL_TASKS T ON T.DECISION_ID = D.DECISION_ID
JOIN BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.DIM_SITES S ON S.SITE_ID = D.SITE_ID
ORDER BY D.CREATED_AT DESC
LIMIT 1;
```

| Field | Value |
|---|---|
| Replay | 14 August 2024, sent 27 December 2026 |
| Site | Simulated Hamilton dairy plant |
| Decision | `request_generator_and_refuel`, decided by the model |
| Evidence | NZ$741.78 per MWh, against NZ$540 diesel cost, for 13.9 minutes, high in both islands |
| Reports cited | `7112_Trading_conduct_report_21-27_July_2024.pdf#2` and `7112_Trading_conduct_report_-_28_July-3_August_2024.pdf#2` |
| Reason | "The price of $741.78/MWh significantly exceeds diesel cost and has persisted for 13.9 minutes with high prices in both islands. Market reports show hydro storage at only 58-59% of historical average with limited gas supply causing sustained high prices above $500/MWh throughout late July-early August, indicating structural supply constraints rather than a brief spike." |
| Outcome | Generator request sent for approval; refuel task created for 8,200 litres |
| Review | Approved by Sean |

The fixed rules allowed this action because the price was above diesel cost, the spike had lasted 10 minutes, and the site had 0.9 hours of fuel, which is less than 4. The model chose it over holding. The same decision appears on the app's **Agent history** page with its cited passages, and the request on the **Approvals** page until it was approved.

## 5. Measured latency for new events

The chosen data route is new events arriving. `ingest/replay.py` stamps each update with `EMITTED_AT` when it is sent. The app's Live replay page saves `SEEN_AT` when the update first appears on screen after passing the dbt checks. The delay is the difference:

```sql
SELECT REPLAY_ID,
       COUNT(*) AS updates_timed,
       ROUND(MEDIAN(DATEDIFF('millisecond', EMITTED_AT, SEEN_AT)) / 1000, 1) AS median_seconds,
       ROUND(MAX(DATEDIFF('millisecond', EMITTED_AT, SEEN_AT)) / 1000, 1) AS longest_seconds,
       ROUND(100 * COUNT_IF(DATEDIFF('second', EMITTED_AT, SEEN_AT) <= 180) / COUNT(*), 0) AS pct_within_3_min
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.APP_EVENT_VIEWS
GROUP BY REPLAY_ID
ORDER BY REPLAY_ID;
```

| replay_id | updates_timed | median_seconds | longest_seconds | pct_within_3_min |
|---|---|---|---|---|
| 2024-08-14_20261227T110836 | 4 | 15.8 | 17.6 | 100 |
| 2024-08-14_20261227T112032 | 13 | 16.9 | 48.1 | 100 |
| 2024-08-14_20261227T212208 | 1 | 12.1 | 12.1 | 100 |
| 2026-07-11_20261227T115646 | 6 | 12.3 | 17.5 | 100 |

The target is 95% of updates within three minutes. Every timed update met it. Only updates sent while the page was open are timed, so the samples are small. The demo replay adds a full run.

## 6. Tracing an extracted field to its source file

The hydro storage figure the agent relies on can be followed back to the PDF it came from. For the week of 7 to 13 July 2024:

**The extracted value**, from `stg_report_facts`:

```sql
SELECT F.REPORT_FILE, F.REPORT_WEEK, F.HYDRO_STORAGE_PCT_OF_AVERAGE, F.HYDRO_STORAGE_PAGE,
       R.SOURCE_URL, R.AVAILABLE_AT, R.AVAILABLE_AT_BASIS
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.STG_REPORT_FACTS F
JOIN BOOTCAMP.STUDENT_YIMU_CAPSTONE.REPORTS R ON R.REPORT_FILE = F.REPORT_FILE
WHERE F.REPORT_WEEK = '7-13 July 2024';
```

| Field | Value |
|---|---|
| Report file | `7112_Trading_conduct_report_-_713_July_2024.pdf` |
| Hydro storage | 67% of historical average, read from page 2 |
| Source | `https://www.ea.govt.nz/documents/7112/2024_Trading_conduct_reports_July-December.zip` |
| Available from | 19 July 2024, 02:18 UTC (the PDF's creation time) |

**The page it was read from**, from `stg_report_pages`, which holds the text `AI_PARSE_DOCUMENT` read from the PDF:

```sql
SELECT PAGE_NUMBER, PAGE_TEXT
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.STG_REPORT_PAGES
WHERE REPORT_FILE = '7112_Trading_conduct_report_-_713_July_2024.pdf' AND PAGE_NUMBER = 2;
```

Page 2 says: "National controlled hydro storage decreased to around 67% of historical average."

**The file itself**, on the stage the parser read:

```sql
LIST @BOOTCAMP.STUDENT_YIMU_CAPSTONE.REPORT_FILES PATTERN = '.*713_July_2024.*';
```

| name | size |
|---|---|
| `report_files/7112_Trading_conduct_report_-_713_July_2024.pdf` | 2,001,408 bytes |

The rule that reads the figure is in `dbt/models/reports/stg_report_facts.sql`: it finds the first page with "N% of historical average" and keeps that page number with the value.
