-- 1. Volume proof. Grain: one row per grid point and publish time.
SELECT
    COUNT(*)                                                 AS raw_rows,
    COUNT(DISTINCT POINT_OF_CONNECTION, PUBLISH_DATETIME)    AS distinct_prices,
    MIN(TRADING_DATE)                                        AS first_day,
    MAX(TRADING_DATE)                                        AS last_day
FROM CAPSTONE_ENERGY.RAW.DISPATCH_PRICES;

-- 2. Files loaded, and files the source does not have.
SELECT STATUS, COUNT(*) AS files, SUM(ROW_COUNT) AS file_rows
FROM CAPSTONE_ENERGY.RAW.PRICE_FILE_LOADS
GROUP BY STATUS;

-- 3. Files whose table rows differ from the downloaded file. Should return nothing.
SELECT l.SOURCE_FILE, l.ROW_COUNT, COUNT(p.SOURCE_FILE) AS table_rows
FROM CAPSTONE_ENERGY.RAW.PRICE_FILE_LOADS l
LEFT JOIN CAPSTONE_ENERGY.RAW.DISPATCH_PRICES p ON p.SOURCE_FILE = l.SOURCE_FILE
WHERE l.STATUS = 'LOADED'
GROUP BY l.SOURCE_FILE, l.ROW_COUNT
HAVING COUNT(p.SOURCE_FILE) <> l.ROW_COUNT;
