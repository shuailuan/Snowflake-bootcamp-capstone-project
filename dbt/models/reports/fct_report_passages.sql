-- One passage per page: pages are short, and a page is what a reader can look up.
-- Anything searching these must filter on available_at first.
{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='report_file',
    tags=['cortex']
) }}

with pages as (
    select pages.*
    from {{ ref('stg_report_pages') }} as pages
    inner join {{ ref('stg_report_facts') }} as facts
        on facts.report_file = pages.report_file
    where facts.rejection_reason is null
        and pages.page_text <> ''
    {% if is_incremental() %}
        and not exists (
            select 1
            from {{ this }} as embedded
            where embedded.report_file = pages.report_file
                and embedded.loaded_at = pages.loaded_at
        )
    {% endif %}
)

select
    report_file || '#' || page_number as passage_id,
    report_file,
    source_url,
    available_at,
    loaded_at,
    page_number,
    page_text,
    ai_embed('{{ var("embedding_model") }}', page_text) as embedding
from pages
