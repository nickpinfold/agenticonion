-- Every ticket has exactly one created event, at the moment the ticket was raised.
select t.ticket_id
from {{ ref('stg_tickets') }} as t
left join {{ ref('stg_ticket_events') }} as e
    on e.ticket_id = t.ticket_id
   and e.event_type = 'created'
group by all
having count(e.event_id) <> 1
    or min(e.event_at) <> min(t.created_at)
