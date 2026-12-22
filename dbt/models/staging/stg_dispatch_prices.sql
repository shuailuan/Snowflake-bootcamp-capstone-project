with typed as (
    select
        {{ typed_price_columns() }},
        source_file,
        source_row_number,
        loaded_at
    from {{ source('raw', 'dispatch_prices') }}
)

select
    *,
    {{ period_columns() }}
from typed
