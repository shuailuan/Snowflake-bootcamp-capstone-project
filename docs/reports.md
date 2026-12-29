# Loading the weekly market reports

The Electricity Authority publishes a [weekly trading conduct report](https://www.ea.govt.nz/data-and-insights/trading-conduct-reports/) as a PDF. The agent will use these for context, such as hydro storage and plant outages.

```
PDF reports -> ingest/reports.py -> stage REPORT_FILES and table REPORTS
            -> dbt: parse pages -> read values -> embed passages
```

## Run

Run `sql/setup.sql` again if you ran it before the report tables were added. It is safe to repeat. Then load the first 12 reports and build the models:

```
python -m ingest.reports --initial
dbt build --project-dir dbt --select stg_report_pages+
```

The 12 reports are the four newest and the four that came before each replay day, about 220 pages. Snowflake charges for each page parsed. Pages are kept after parsing, even with `--full-refresh`.

In Airflow, trigger `report_weekly` with `initial` set to true instead of the first command. After that, it loads new reports every Thursday at noon New Zealand time. Run the same `dbt build` command after each run, so the new reports are parsed and embedded.

Your Snowflake role needs access to Cortex AI. The models use `AI_PARSE_DOCUMENT` and `AI_EMBED`. If they are not available, build everything else with:

```
dbt build --project-dir dbt --exclude stg_report_pages+
```

## Models

| Model | One row per | Purpose |
|---|---|---|
| `stg_report_pages` | report page | Text from the PDF |
| `stg_report_facts` | report | Week, average price and hydro storage, with page numbers |
| `fct_report_passages` | report page | Text and embedding, for the agent to search |
| `quarantine_reports` | rejected report | Reports that could not be read or failed a check |

## Keeping the replay honest

`available_at` is when a report could first be read, in UTC. Every search must filter on it, or a replay could use a report written after the spike:

```sql
SELECT report_file, page_number, page_text
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_REPORT_PASSAGES
WHERE available_at <= '2024-08-13 17:00:00'  -- 5:00 am on 14 August in New Zealand
ORDER BY VECTOR_COSINE_SIMILARITY(
    embedding,
    AI_EMBED('snowflake-arctic-embed-l-v2.0-8k', 'hydro storage and gas supply')
) DESC
LIMIT 3;
```

The date on a report's cover is too early to use. The 4 to 10 August 2024 report says 12 August, but its PDF was created on 14 August at 10:25 am, after the replayed spike began. Single PDFs use the website's file date. Reports from ZIP files use the PDF's creation time, which is an estimate.
