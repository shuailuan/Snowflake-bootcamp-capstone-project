{# Shared by the daily files and the live events, so both follow the same rules. #}

{% macro typed_price_columns() %}
        try_to_date(trading_date) as trading_date,
        try_to_number(trading_period) as trading_period,
        convert_timezone('UTC', try_cast(publish_datetime as timestamp_tz))::timestamp_ntz
            as published_at,
        nullif(trim(point_of_connection), '') as grid_point,
        nullif(trim(island), '') as island,
        is_proxy_price_flag = 'Y' as is_proxy_price,
        try_to_double(dollars_per_megawatt_hour) as price
{% endmacro %}

{# Adding minutes after converting to UTC keeps daylight-saving days correct. #}
{% macro period_columns() %}
    dateadd(
        'minute',
        30 * (trading_period - 1),
        convert_timezone('Pacific/Auckland', 'UTC', trading_date::timestamp_ntz)
    ) as period_starts_at,
    convert_timezone(
        'Pacific/Auckland', 'UTC', dateadd('day', 1, trading_date)::timestamp_ntz
    ) as day_ends_at
{% endmacro %}

{% macro failed_price_rule() %}
        case
            when grid_point is null then 'missing_grid_point'
            when published_at is null then 'invalid_publish_time'
            when trading_date is null then 'invalid_trading_date'
            when trading_period is null
                or trading_period < 1
                or period_starts_at >= day_ends_at then 'invalid_trading_period'
            when price is null then 'missing_or_invalid_price'
            when price not between {{ var('min_price') }} and {{ var('max_price') }}
                then 'price_out_of_range'
        end
{% endmacro %}

{# Normal prices appear up to about 80 seconds before their period. Earlier ones are the
   forecast the Authority uses when it has no dispatch price. #}
{% macro is_forecast_price() %}
    published_at < dateadd('minute', -2, period_starts_at)
{% endmacro %}
