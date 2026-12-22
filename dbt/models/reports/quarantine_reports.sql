{{ config(materialized='view') }}

select
    reports.report_file,
    reports.source_url,
    coalesce(facts.rejection_reason, 'could_not_be_parsed') as rejection_reason
from {{ source('raw', 'reports') }} as reports
left join {{ ref('stg_report_facts') }} as facts
    on facts.report_file = reports.report_file
where facts.report_file is null
    or facts.rejection_reason is not null
