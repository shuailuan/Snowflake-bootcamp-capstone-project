-- Domain rule: the price is inside the plausible range and the trading period
-- exists on that date (46, 48 or 50 periods, because of daylight saving).
select prices.*
from {{ ref('fct_dispatch_prices') }} as prices
where prices.price not between {{ var('min_price') }} and {{ var('max_price') }}
    or prices.trading_period < 1
    or prices.period_starts_at >= convert_timezone(
        'Pacific/Auckland', 'UTC', dateadd('day', 1, prices.trading_date)::timestamp_ntz
    )
