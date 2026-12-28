select
    site_id,
    site_name,
    grid_point,
    load_mw,
    generator_mw,
    tank_litres,
    fuel_litres,
    reserve_litres,
    litres_per_kwh,
    litres_per_kwh * 1000 * {{ var('diesel_price_per_litre') }} as diesel_cost_per_mwh,
    {{ var('spike_price') }} as spike_price,
    greatest(fuel_litres - reserve_litres, 0) / (generator_mw * 1000 * litres_per_kwh)
        as fuel_hours_available
from {{ ref('simulated_sites') }}
