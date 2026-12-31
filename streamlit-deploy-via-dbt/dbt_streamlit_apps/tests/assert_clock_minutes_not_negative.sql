-- Business minutes can never exceed calendar minutes, and neither can be negative.
select ticket_id
from {{ ref('int_ticket_clock_minutes') }}
where new_business_minutes < 0
   or active_business_minutes < 0
   or new_business_minutes > new_calendar_minutes
   or active_business_minutes > active_calendar_minutes
