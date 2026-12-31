-- ====================STG_TICKETS====================
-- One row per ticket as raised. Source quirks handled here:
--   channel arrives in mixed case with stray spaces ('Email ', 'PORTAL')
--   priority arrives as 'P2', 'p2' or '2'

select
    ticket_id,
    customer_id,
    cast(created_at as {{ type_ts() }})                       as created_at,
    lower(trim(channel))                                as channel,
    case
        when upper(trim(priority)) like 'P%' then upper(trim(priority))
        else 'P' || trim(priority)
    end                                                 as priority,
    lower(trim(category))                               as category,
    lower(trim(subject_code))                           as subject_code
from {{ ref('raw_tickets') }}
