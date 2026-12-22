{{ config(materialized='view') }}

select * exclude (rejection_reason)
from {{ ref('int_prices_checked') }}
where rejection_reason is null
