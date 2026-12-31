-- A ticket raised and answered on the same public holiday spent no business
-- minutes waiting: the business-hours clock does not run on holidays.
select f.ticket_id
from {{ ref('fct_ticket') }} as f
inner join {{ ref('dim_date') }} as d
    on d.calendar_date = f.created_date
where {{ is_true('d.is_public_holiday') }}
  and f.sla_clock = 'business_hours'
  and cast(f.first_responded_at as date) = f.created_date
  and f.response_minutes > 0
