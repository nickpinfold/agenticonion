-- ====================INT_TICKET_CLOCK_MINUTES====================
-- Minutes each ticket spent in each status, on both SLA clocks:
--   calendar minutes  every minute (the 24x7 clock, used for P1)
--   business minutes  only 08:00-18:00 on business days, so nights, weekends
--                     and New Zealand public holidays do not count
-- Each status interval is cut into the calendar days it touches; the business
-- minutes of a day are its overlap with that day's business window.

with intervals as (
    select * from {{ ref('int_ticket_status_intervals') }}
),

days as (
    select * from {{ ref('int_calendar_days') }}
),

interval_days as (
    select
        i.ticket_id,
        i.status,
        i.valid_from,
        i.valid_to,
        case
            when {{ is_true('d.is_business_day') }} then greatest(0, {{ dbt.datediff(
                'greatest(i.valid_from, d.business_open_at)',
                'least(i.valid_to, d.business_close_at)',
                'minute') }})
            else 0
        end                                                             as business_minutes
    from intervals as i
    inner join days as d
        on d.calendar_date >= cast(i.valid_from as date)
       and d.calendar_date <= cast(i.valid_to as date)
),

per_interval as (
    select
        ticket_id,
        status,
        valid_from,
        valid_to,
        sum(business_minutes)                                           as business_minutes
    from interval_days
    group by all
)

select
    ticket_id,
    sum(case when status = 'new' then business_minutes else 0 end)     as new_business_minutes,
    sum(case when status = 'new'
             then {{ dbt.datediff('valid_from', 'valid_to', 'minute') }} else 0 end)
                                                                        as new_calendar_minutes,
    sum(case when status in ('new', 'open') then business_minutes else 0 end)
                                                                        as active_business_minutes,
    sum(case when status in ('new', 'open')
             then {{ dbt.datediff('valid_from', 'valid_to', 'minute') }} else 0 end)
                                                                        as active_calendar_minutes,
    sum(case when status = 'pending_customer'
             then {{ dbt.datediff('valid_from', 'valid_to', 'minute') }} else 0 end)
                                                                        as pending_calendar_minutes
from per_interval
group by all
