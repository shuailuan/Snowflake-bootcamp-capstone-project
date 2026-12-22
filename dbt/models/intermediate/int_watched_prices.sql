-- Dispatch prices at the simulated sites, plus the two reference points used to tell
-- a national spike from a local one.
with watched as (
    select grid_point from {{ ref('dim_sites') }}
    union
    select 'OTA2201'
    union
    select 'BEN2201'
),

prices as (
    select
        prices.grid_point,
        prices.published_at,
        prices.price,
        lead(prices.published_at) over (
            partition by prices.grid_point order by prices.published_at
        ) as next_published_at
    from {{ ref('fct_dispatch_prices') }} as prices
    inner join watched on watched.grid_point = prices.grid_point
    where not prices.is_forecast_price
)

select
    grid_point,
    published_at,
    price,
    price >= {{ var('spike_price') }} as is_spike,
    -- A price stands until the next one. The limit stops a gap in the source from
    -- looking like a long spike.
    least(
        coalesce(datediff('second', published_at, next_published_at), 300), 1800
    ) / 60.0 as minutes_in_force
from prices
