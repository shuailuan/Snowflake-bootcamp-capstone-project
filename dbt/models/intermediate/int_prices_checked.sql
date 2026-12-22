{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='source_file'
) }}

{# Work is chosen by file, not by newest load time. Two months can load at once, so a
   file with an earlier time can still arrive later. #}
with
{% if is_incremental() %}
source_files as (
    select source_file, max(loaded_at) as loaded_at
    from {{ ref('stg_dispatch_prices') }}
    group by source_file
),

checked_files as (
    select source_file, max(loaded_at) as loaded_at
    from {{ this }}
    group by source_file
),

new_files as (
    select source_files.source_file
    from source_files
    left join checked_files on checked_files.source_file = source_files.source_file
    where checked_files.source_file is null
        or source_files.loaded_at > checked_files.loaded_at
),
{% endif %}

prices as (
    select *
    from {{ ref('stg_dispatch_prices') }}
    {% if is_incremental() %}
    where source_file in (select source_file from new_files)
    {% endif %}
),

checked as (
    select
        *,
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
        end as failed_rule
    from prices
),

numbered as (
    select
        *,
        row_number() over (
            partition by grid_point, published_at, failed_rule
            order by source_file, source_row_number
        ) as copy_number
    from checked
)

{% if is_incremental() %}
, existing as (
    select grid_point, published_at
    from {{ this }}
    where rejection_reason is null
        and source_file not in (select source_file from new_files)
        and trading_date >= (select min(trading_date) from prices)
)
{% endif %}

select
    numbered.trading_date,
    numbered.trading_period,
    numbered.period_starts_at,
    numbered.published_at,
    numbered.grid_point,
    numbered.island,
    numbered.is_proxy_price,
    -- Normal prices appear up to about 80 seconds before their period. Earlier ones
    -- are the forecast the Authority uses when it has no dispatch price.
    numbered.published_at < dateadd('minute', -2, numbered.period_starts_at) as is_forecast_price,
    numbered.price,
    case
        when numbered.failed_rule is not null then numbered.failed_rule
        when numbered.copy_number > 1 then 'duplicate'
        {% if is_incremental() %}
        when existing.grid_point is not null then 'duplicate'
        {% endif %}
    end as rejection_reason,
    numbered.source_file,
    numbered.source_row_number,
    numbered.loaded_at
from numbered
{% if is_incremental() %}
left join existing
    on existing.grid_point = numbered.grid_point
    and existing.published_at = numbered.published_at
{% endif %}
