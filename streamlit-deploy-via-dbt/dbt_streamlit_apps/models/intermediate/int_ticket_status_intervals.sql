-- ====================INT_TICKET_STATUS_INTERVALS====================
-- One row per stretch of time a ticket spent in one status. The last stretch runs
-- to the extract timestamp, the "now" of the RAW snapshot.
--   new               raised, not yet answered: the response clock runs
--   open              being worked: the resolution clock runs
--   pending_customer  waiting on the customer: the resolution clock pauses
--   resolved, closed  done (a reopen starts a new open stretch)

with status_events as (
    select ticket_id, event_id, event_at, new_status
    from {{ ref('stg_ticket_events') }}
    where new_status is not null
),

intervals as (
    select
        ticket_id,
        new_status                                                      as status,
        lag(new_status) over (partition by ticket_id order by event_at, event_id)
                                                                        as previous_status,
        event_at                                                        as valid_from,
        coalesce(
            lead(event_at) over (partition by ticket_id order by event_at, event_id),
            cast('{{ var("extract_at") }}' as {{ type_ts() }})
        )                                                               as valid_to,
        row_number() over (partition by ticket_id order by event_at desc, event_id desc)
                                                                        as recency_rank
    from status_events
)

select
    ticket_id,
    status,
    previous_status,
    valid_from,
    valid_to,
    {{ bool_expr('recency_rank = 1') }}                                 as is_current,
    {{ bool_expr("status = 'open' and previous_status = 'resolved'") }} as is_reopen
from intervals
