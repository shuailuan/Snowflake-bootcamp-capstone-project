{{ config(materialized='incremental', incremental_strategy='append') }}

with typed as (
    select
        {{ typed_price_columns() }},
        replay_id,
        event_number,
        row_number_in_event,
        emitted_at
    from {{ source('raw', 'price_events') }} as events
    {% if is_incremental() %}
    where not exists (
        select 1
        from {{ this }} as done
        where done.replay_id = events.replay_id
            and done.event_number = events.event_number
    )
    {% endif %}
),

with_periods as (
    select
        *,
        {{ period_columns() }}
    from typed
),

checked as (
    select
        *,
        {{ failed_price_rule() }} as failed_rule,
        {{ is_forecast_price() }} as is_forecast_price
    from with_periods
),

numbered as (
    select
        *,
        row_number() over (
            partition by replay_id, grid_point, published_at, failed_rule
            order by event_number, row_number_in_event
        ) as copy_number
    from checked
)

select
    numbered.* exclude (failed_rule, copy_number, day_ends_at),
    case
        when numbered.failed_rule is not null then numbered.failed_rule
        when numbered.copy_number > 1 then 'duplicate'
        {% if is_incremental() %}
        when existing.grid_point is not null then 'duplicate'
        {% endif %}
    end as rejection_reason
from numbered
{% if is_incremental() %}
left join {{ this }} as existing
    on existing.replay_id = numbered.replay_id
    and existing.grid_point = numbered.grid_point
    and existing.published_at = numbered.published_at
    and existing.rejection_reason is null
{% endif %}
