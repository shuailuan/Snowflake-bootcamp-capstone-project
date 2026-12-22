-- Snowflake charges for each page parsed, so a report is parsed once and kept,
-- even when dbt runs with --full-refresh.
{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='report_file',
    full_refresh=false,
    tags=['cortex']
) }}

with reports as (
    select reports.report_file, reports.source_url, reports.available_at, reports.loaded_at
    from {{ source('raw', 'reports') }} as reports
    {% if is_incremental() %}
    where not exists (
        select 1
        from {{ this }} as parsed
        where parsed.report_file = reports.report_file
            and parsed.loaded_at = reports.loaded_at
    )
    {% endif %}
),

parsed as (
    select
        *,
        ai_parse_document(
            to_file('@BOOTCAMP.STUDENT_YIMU_CAPSTONE.REPORT_FILES', report_file),
            {'mode': 'OCR', 'page_split': true}
        ) as document
    from reports
)

select
    parsed.report_file,
    parsed.source_url,
    parsed.available_at,
    parsed.loaded_at,
    page.value:index::int + 1 as page_number,
    trim(regexp_replace(page.value:content::varchar, '[[:space:]]+', ' ')) as page_text
from parsed,
    lateral flatten(input => parsed.document:pages) as page
