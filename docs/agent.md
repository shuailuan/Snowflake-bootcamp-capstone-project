# Replaying a spike and running the agent

The replay sends a past day's prices as if they were arriving now. dbt checks each batch, and the agent acts only if every check passes.

```
ingest/replay.py -> PRICE_EVENTS -> dbt live models and tests -> agent/decide.py
                                                                                 -> DECISIONS
                                                                                 -> GENERATOR_REQUESTS
                                                                                 -> REFUEL_TASKS
```

## Run

First finish the steps in [Load prices](ingestion.md), [Run dbt](dbt.md) and [Load reports](reports.md). Run `sql/setup.sql` again if you ran it before the agent tables were added.

In one terminal, start the agent:

```
python -m agent.loop
```

If dbt is in another Python environment, add `--dbt <path to dbt>`.

In a second terminal, start a replay:

```
python -m ingest.replay --day 2024-08-14 --start 05:00 --end 06:00 --bad-records
```

This sends one price update every 30 seconds. Change the pace with `--seconds`. Then replay the short spike:

```
python -m ingest.replay --day 2026-07-11 --start 18:20 --end 19:10
```

Watch it in the [app](app.md), or see what the agent did in SQL:

```sql
SELECT * FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.DECISIONS ORDER BY CREATED_AT DESC;
SELECT * FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.QUARANTINE_EVENTS;
```

## How it decides

Fixed rules come first. The agent holds, without asking the language model, if:

- the grid price is not above the site's diesel cost
- the spike has lasted less than 10 minutes
- the tank holds less than half an hour of usable fuel

Otherwise the language model chooses between holding and one permitted action:

| Usable fuel | Permitted action |
|---|---|
| 4 hours or more | Request the generator |
| Less than 4 hours | Request the generator and create a refuel task |

The model sees the live figures and three passages from the last two reports that were available at that moment. If the model cannot be reached, or its answer is unreadable or not permitted, the agent holds. Citations to passages it was not given are dropped.

A spike gets at most one generator request per site. A held spike is reviewed again after 15 minutes. Each decision is logged with its evidence and outcome, in the same transaction as the action.

A generator request stays `PENDING` until a person approves it. Nothing here controls real equipment.

## Bad records

`--bad-records` adds three faults to the third event: a repeated price, a missing price and an impossible price of NZ$9,999,999. All three should appear in `QUARANTINE_EVENTS`.
