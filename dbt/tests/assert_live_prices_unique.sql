{{ config(tags=['live']) }}

select replay_id, grid_point, published_at
from {{ ref('fct_live_prices') }}
group by replay_id, grid_point, published_at
having count(*) > 1
