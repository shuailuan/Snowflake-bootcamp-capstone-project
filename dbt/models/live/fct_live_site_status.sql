-- What the agent sees: each site's latest price and how long the current spike has run.
-- One row per replay and simulated site.
with prices as (
    select
        *,
        price >= {{ var('spike_price') }} as is_spike
    from {{ ref('fct_live_prices') }}
    where not is_forecast_price
),

national as (
    select replay_id, published_at
    from prices
    where grid_point in ('OTA2201', 'BEN2201')
    group by replay_id, published_at
    having count_if(is_spike) = 2
),

flagged as (
    select
        *,
        case
            when is_spike
                and coalesce(
                    lag(is_spike) over (
                        partition by replay_id, grid_point order by published_at
                    ), false
                )
                and datediff(
                    'second',
                    lag(published_at) over (
                        partition by replay_id, grid_point order by published_at
                    ),
                    published_at
                ) <= 1800 then 0
            else 1
        end as starts_new_run
    from prices
),

runs as (
    select
        *,
        sum(starts_new_run) over (
            partition by replay_id, grid_point order by published_at
            rows between unbounded preceding and current row
        ) as run_number
    from flagged
),

measured as (
    select
        *,
        min(published_at) over (partition by replay_id, grid_point, run_number) as run_started_at,
        max(price) over (partition by replay_id, grid_point, run_number) as run_peak_price,
        row_number() over (
            partition by replay_id, grid_point order by published_at desc
        ) as recency
    from runs
)

select
    measured.replay_id,
    sites.site_id,
    sites.site_name,
    sites.grid_point,
    measured.published_at as price_time,
    measured.emitted_at,
    measured.price,
    measured.is_spike,
    {{ var('spike_price') }} as spike_price,
    measured.run_started_at as spike_started_at,
    measured.run_peak_price as peak_price,
    datediff('second', measured.run_started_at, measured.published_at) / 60.0 as spike_minutes,
    national.published_at is not null as is_national,
    sites.diesel_cost_per_mwh,
    sites.fuel_hours_available,
    sites.generator_mw,
    sites.tank_litres,
    sites.fuel_litres
from measured
inner join {{ ref('dim_sites') }} as sites
    on sites.grid_point = measured.grid_point
left join national
    on national.replay_id = measured.replay_id
    and national.published_at = measured.published_at
where measured.recency = 1
