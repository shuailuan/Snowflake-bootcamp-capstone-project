with prices as (
    select * from {{ ref('int_watched_prices') }}
),

-- True when both islands' reference prices are high at the same moment.
national as (
    select published_at
    from prices
    where grid_point in ('OTA2201', 'BEN2201')
    group by published_at
    having count_if(is_spike) = 2
),

flagged as (
    select
        *,
        lag(is_spike) over (partition by grid_point order by published_at) as was_spike,
        lag(published_at) over (partition by grid_point order by published_at)
            as previous_published_at
    from prices
),

numbered as (
    select
        *,
        sum(
            case
                when is_spike and (
                    not coalesce(was_spike, false)
                    or datediff('second', previous_published_at, published_at) > 1800
                ) then 1
                else 0
            end
        ) over (
            partition by grid_point order by published_at
            rows between unbounded preceding and current row
        ) as spike_number
    from flagged
)

select
    numbered.grid_point || '_' || to_char(min(numbered.published_at), 'YYYYMMDDHH24MISS') as spike_id,
    numbered.grid_point,
    min(numbered.published_at) as started_at,
    max(numbered.published_at) as last_price_at,
    count(*) as price_count,
    sum(numbered.minutes_in_force) as duration_minutes,
    max(numbered.price) as peak_price,
    sum(numbered.price * numbered.minutes_in_force) / sum(numbered.minutes_in_force)
        as average_price,
    count(national.published_at) > 0 as is_national
from numbered
left join national on national.published_at = numbered.published_at
where numbered.is_spike
group by numbered.grid_point, numbered.spike_number
