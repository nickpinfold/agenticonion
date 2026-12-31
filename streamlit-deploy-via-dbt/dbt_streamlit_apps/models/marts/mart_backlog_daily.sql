-- ====================MART_BACKLOG_DAILY====================
-- Flow and backlog by day and priority: tickets raised, tickets resolved, and
-- tickets still open (new, open or waiting on the customer) at the end of the day.

with days as (
    select
        calendar_date,
        is_business_day,
        is_public_holiday,
        holiday_name,
        -- Midnight at the end of the day, or the extract time on the last day.
        least(
            -- cast back: on BigQuery dbt.dateadd returns a DATETIME
            cast({{ dbt.dateadd('day', 1, 'cast(calendar_date as ' ~ type_ts() ~ ')') }} as {{ type_ts() }}),
            cast('{{ var("extract_at") }}' as {{ type_ts() }})
        )                                                                   as end_of_day
    from {{ ref('dim_date') }}
    where calendar_date >= cast('{{ var("calendar_start") }}' as date)
      and calendar_date <= cast(cast('{{ var("extract_at") }}' as {{ type_ts() }}) as date)
),

priorities as (
    select priority from {{ ref('stg_sla_policies') }}
),

grid as (
    select d.*, p.priority
    from days as d
    cross join priorities as p
),

raised as (
    select created_date as calendar_date, priority, count(*) as raised
    from {{ ref('fct_ticket') }}
    group by all
),

resolved as (
    select cast(last_resolved_at as date) as calendar_date, priority, count(*) as resolved
    from {{ ref('fct_ticket') }}
    where {{ is_true('is_resolved') }}
    group by all
),

open_at_end as (
    select
        g.calendar_date,
        g.priority,
        count(*)                                                            as open_tickets,
        sum(case when i.status = 'pending_customer' then 1 else 0 end)     as pending_customer_tickets
    from grid as g
    inner join {{ ref('int_ticket_status_intervals') }} as i
        on i.valid_from < g.end_of_day
       and i.valid_to >= g.end_of_day
       and i.status in ('new', 'open', 'pending_customer')
    inner join {{ ref('stg_tickets') }} as t
        on t.ticket_id = i.ticket_id
       and t.priority = g.priority
    group by all
)

select
    g.calendar_date,
    g.priority,
    g.is_business_day,
    g.is_public_holiday,
    g.holiday_name,
    coalesce(r.raised, 0)                                                   as raised,
    coalesce(s.resolved, 0)                                                 as resolved,
    coalesce(o.open_tickets, 0)                                             as open_tickets,
    coalesce(o.pending_customer_tickets, 0)                                 as pending_customer_tickets
from grid as g
left join raised as r on r.calendar_date = g.calendar_date and r.priority = g.priority
left join resolved as s on s.calendar_date = g.calendar_date and s.priority = g.priority
left join open_at_end as o on o.calendar_date = g.calendar_date and o.priority = g.priority
