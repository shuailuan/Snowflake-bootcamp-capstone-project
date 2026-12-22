-- Every raw row must end up either valid or in quarantine.
with raw_rows as (
    select count(*) as row_count from {{ source('raw', 'dispatch_prices') }}
),

checked_rows as (
    select count(*) as row_count from {{ ref('int_prices_checked') }}
)

select raw_rows.row_count as raw_rows, checked_rows.row_count as checked_rows
from raw_rows
cross join checked_rows
where raw_rows.row_count <> checked_rows.row_count
