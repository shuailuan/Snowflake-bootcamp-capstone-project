{{ config(tags=['live']) }}

-- Events that dbt has checked must keep every row, valid or in quarantine.
with sent as (
    select replay_id, event_number, count(*) as row_count
    from {{ source('raw', 'price_events') }}
    group by replay_id, event_number
),

checked as (
    select replay_id, event_number, count(*) as row_count
    from {{ ref('int_events_checked') }}
    group by replay_id, event_number
)

select checked.*
from checked
inner join sent
    on sent.replay_id = checked.replay_id
    and sent.event_number = checked.event_number
where sent.row_count <> checked.row_count
