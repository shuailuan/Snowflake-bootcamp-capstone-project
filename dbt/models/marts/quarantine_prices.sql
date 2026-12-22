{{ config(materialized='view') }}

-- The original text values, so a reviewer can see exactly what was wrong.
select
    checked.rejection_reason,
    raw.trading_date,
    raw.trading_period,
    raw.publish_datetime,
    raw.point_of_connection,
    raw.dollars_per_megawatt_hour,
    checked.source_file,
    checked.source_row_number,
    checked.loaded_at
from {{ ref('int_prices_checked') }} as checked
inner join {{ source('raw', 'dispatch_prices') }} as raw
    on raw.source_file = checked.source_file
    and raw.source_row_number = checked.source_row_number
where checked.rejection_reason is not null
