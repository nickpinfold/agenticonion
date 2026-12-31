-- ====================MART_SLA_DAILY====================
-- SLA performance by the day tickets were raised, priority and customer segment.
-- Counts and sums only, so any roll-up (week, month, all segments) stays correct.

select
    t.created_date,
    d.week_start,
    d.month_start,
    t.priority,
    t.customer_segment,
    count(*)                                                                as tickets,
    sum(case when {{ is_true('t.is_responded') }} then 1 else 0 end)                        as responded,
    sum(case when {{ is_true('t.response_sla_met') }} then 1 else 0 end)                    as response_met,
    sum(case when {{ is_false('t.response_sla_met') }} then 1 else 0 end)            as response_breached,
    sum(case when {{ is_true('t.is_resolved') }} then 1 else 0 end)                         as resolved,
    sum(case when {{ is_true('t.resolution_sla_met') }} then 1 else 0 end)                  as resolution_met,
    sum(case when {{ is_false('t.resolution_sla_met') }} then 1 else 0 end)          as resolution_breached,
    sum(case when t.csat_score is not null then 1 else 0 end)              as csat_responses,
    sum(t.csat_score)                                                       as csat_score_total
from {{ ref('fct_ticket') }} as t
inner join {{ ref('dim_date') }} as d
    on d.calendar_date = t.created_date
group by all
