-- 1. Volume proof. Grain: one row per grid point and publish time.
SELECT
    COUNT(*)                                                 AS raw_rows,
    COUNT(DISTINCT POINT_OF_CONNECTION, PUBLISH_DATETIME)    AS distinct_prices,
    MIN(TRADING_DATE)                                        AS first_day,
    MAX(TRADING_DATE)                                        AS last_day
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.DISPATCH_PRICES;

-- 2. Files loaded, and files the source does not have.
SELECT STATUS, COUNT(*) AS files, SUM(ROW_COUNT) AS file_rows
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.PRICE_FILE_LOADS
GROUP BY STATUS;

-- 3. Files whose table rows differ from the downloaded file. Should return nothing.
SELECT l.SOURCE_FILE, l.ROW_COUNT, COUNT(p.SOURCE_FILE) AS table_rows
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.PRICE_FILE_LOADS l
LEFT JOIN BOOTCAMP.STUDENT_YIMU_CAPSTONE.DISPATCH_PRICES p ON p.SOURCE_FILE = l.SOURCE_FILE
WHERE l.STATUS = 'LOADED'
GROUP BY l.SOURCE_FILE, l.ROW_COUNT
HAVING COUNT(p.SOURCE_FILE) <> l.ROW_COUNT;

-- The rest need dbt. See docs/dbt.md.

-- 4. Volume proof after the dbt checks. The two counts should match.
SELECT COUNT(*) AS total_rows,
       COUNT(DISTINCT GRID_POINT, PUBLISHED_AT) AS distinct_prices
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_DISPATCH_PRICES;

-- 5. The ten newest daily files.
SELECT SOURCE_FILE, TRADING_DATE, STATUS, ROW_COUNT, CHECKED_AT
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.PRICE_FILE_LOADS
ORDER BY TRADING_DATE DESC
LIMIT 10;

-- 6. Weekly reports loaded. See docs/reports.md.
SELECT REPORT_FILE, AVAILABLE_AT, AVAILABLE_AT_BASIS, LOADED_AT
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.REPORTS
ORDER BY AVAILABLE_AT DESC;

-- 7. The passages the agent could read at 5:00 am on 14 August 2024 in New Zealand.
--    Calls AI_EMBED once.
SELECT REPORT_FILE, PAGE_NUMBER, PAGE_TEXT
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_REPORT_PASSAGES
WHERE AVAILABLE_AT <= '2024-08-13 17:00:00'
ORDER BY VECTOR_COSINE_SIMILARITY(
    EMBEDDING,
    AI_EMBED('snowflake-arctic-embed-l-v2.0-8k', 'hydro storage and gas supply')
) DESC
LIMIT 3;

-- 8. The agent's latest decisions. See docs/agent.md.
SELECT CREATED_AT, REPLAY_ID, SITE_ID, DECISION, DECIDED_BY, REASON, OUTCOME
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.DECISIONS
ORDER BY CREATED_AT DESC
LIMIT 50;

-- 9. Holds because the language model could not be reached. Should return nothing.
SELECT CREATED_AT, REPLAY_ID, SITE_ID
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.DECISIONS
WHERE REASON = 'The model could not be reached.';
