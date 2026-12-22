-- What running the generator for a whole spike would have cost and saved.
-- This is hindsight for the app. The agent must judge a live spike before it ends.
select
    sites.site_id || '_' || spikes.spike_id as site_spike_id,
    sites.site_id,
    spikes.spike_id,
    spikes.started_at,
    spikes.duration_minutes,
    spikes.peak_price,
    spikes.average_price,
    spikes.is_national,
    sites.diesel_cost_per_mwh,
    sites.fuel_hours_available,
    spikes.average_price > sites.diesel_cost_per_mwh as is_above_diesel_cost,
    (spikes.average_price - sites.diesel_cost_per_mwh)
        * sites.generator_mw
        * spikes.duration_minutes / 60 as net_saving
from {{ ref('fct_price_spikes') }} as spikes
inner join {{ ref('dim_sites') }} as sites
    on sites.grid_point = spikes.grid_point
