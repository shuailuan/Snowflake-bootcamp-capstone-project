-- Values read from each report, with the page each came from.
{% set week = "Trading conduct report ([0-9][^$:.]{3,40}20[0-9]{2})" %}
{% set storage = "([0-9]+)% of (the )?historical average" %}
{% set price = "average (wholesale )?spot price (for the week|across all nodes) was [$]([0-9,]+)" %}

with pages as (
    select
        *,
        regexp_substr(page_text, '{{ week }}', 1, 1, 'e', 1) as week_text,
        try_to_number(regexp_substr(page_text, '{{ storage }}', 1, 1, 'e', 1)) as storage_value,
        try_to_number(
            replace(regexp_substr(page_text, '{{ price }}', 1, 1, 'e', 3), ',', '')
        ) as price_value
    from {{ ref('stg_report_pages') }}
),

facts as (
    select
        report_file,
        source_url,
        available_at,
        min_by(week_text, iff(week_text is not null, page_number, null)) as report_week,
        min_by(storage_value, iff(storage_value is not null, page_number, null))
            as hydro_storage_pct_of_average,
        min(iff(storage_value is not null, page_number, null)) as hydro_storage_page,
        min_by(price_value, iff(price_value is not null, page_number, null)) as average_price,
        min(iff(price_value is not null, page_number, null)) as average_price_page
    from pages
    group by report_file, source_url, available_at
)

select
    *,
    case
        when hydro_storage_pct_of_average is null then 'hydro_storage_not_found'
        when hydro_storage_pct_of_average not between 1 and 400 then 'hydro_storage_out_of_range'
        when average_price is null then 'average_price_not_found'
    end as rejection_reason
from facts
