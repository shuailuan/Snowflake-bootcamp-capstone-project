-- Key integrity: one valid price per grid point and publish time.
select grid_point, published_at, count(*) as copies
from {{ ref('fct_dispatch_prices') }}
group by grid_point, published_at
having count(*) > 1
