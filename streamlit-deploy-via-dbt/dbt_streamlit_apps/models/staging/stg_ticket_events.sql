-- ====================STG_TICKET_EVENTS====================
-- One row per lifecycle event. Source quirks handled here:
--   about 0.3% of events arrive twice with the same event_id: keep one
--   auto-routed assignments carry an empty agent_id: made null

select
    event_id,
    ticket_id,
    cast(event_at as {{ type_ts() }})                         as event_at,
    lower(trim(event_type))                             as event_type,
    nullif(lower(trim(new_status)), '')                 as new_status,
    nullif(trim(agent_id), '')                          as agent_id
from {{ ref('raw_ticket_events') }}
qualify row_number() over (partition by event_id order by event_at) = 1
