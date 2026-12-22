select * exclude (rejection_reason)
from {{ ref('int_events_checked') }}
where rejection_reason is null
