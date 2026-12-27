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

SELECT * 
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.DISPATCH_PRICES; 

SELECT count(*), count(distinct trading_date)
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE.PRICE_FILE_LOADS

SELECT COUNT(*) AS TOTAL_ROWS,
       COUNT(DISTINCT grid_point, published_at) AS DISTINCT_PRICES
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_DISPATCH_PRICES;


SELECT report_file, page_number, page_text
FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_ANALYTICS.FCT_REPORT_PASSAGES
WHERE available_at <= '2024-08-13 17:00:00'  -- 5:00 am on 14 August in New Zealand
ORDER BY VECTOR_COSINE_SIMILARITY(
    embedding,
    AI_EMBED('snowflake-arctic-embed-l-v2.0-8k', 'hydro storage and gas supply')
) DESC
LIMIT 3;

SELECT * FROM BOOTCAMP.STUDENT_YIMU_CAPSTONE_AGENT.DECISIONS ORDER BY CREATED_AT DESC;
