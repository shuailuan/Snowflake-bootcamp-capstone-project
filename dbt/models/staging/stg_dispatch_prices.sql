with typed as (
    select
        try_to_date(trading_date) as trading_date,
        try_to_number(trading_period) as trading_period,
        convert_timezone('UTC', try_cast(publish_datetime as timestamp_tz))::timestamp_ntz as published_at,
        nullif(trim(point_of_connection), '') as grid_point,
        nullif(trim(island), '') as island,
        is_proxy_price_flag = 'Y' as is_proxy_price,
        try_to_double(dollars_per_megawatt_hour) as price,
        source_file,
        source_row_number,
        loaded_at
    from {{ source('raw', 'dispatch_prices') }}
)

select
    *,
    -- Adding minutes after converting to UTC keeps daylight-saving days correct.
    dateadd(
        'minute',
        30 * (trading_period - 1),
        convert_timezone('Pacific/Auckland', 'UTC', trading_date::timestamp_ntz)
    ) as period_starts_at,
    convert_timezone(
        'Pacific/Auckland', 'UTC', dateadd('day', 1, trading_date)::timestamp_ntz
    ) as day_ends_at
from typed
