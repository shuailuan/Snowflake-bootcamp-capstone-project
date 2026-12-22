select
    checked.rejection_reason,
    events.*
from {{ ref('int_events_checked') }} as checked
inner join {{ source('raw', 'price_events') }} as events
    on events.replay_id = checked.replay_id
    and events.event_number = checked.event_number
    and events.row_number_in_event = checked.row_number_in_event
where checked.rejection_reason is not null
