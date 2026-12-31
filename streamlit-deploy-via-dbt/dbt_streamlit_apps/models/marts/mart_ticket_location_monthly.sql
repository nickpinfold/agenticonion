-- ====================MART_TICKET_LOCATION_MONTHLY====================
-- Tickets by the H3 cell they were raised from, at resolutions 8, 9 and 10, by
-- month raised, priority and customer segment. Counts and sums only, so the map
-- can apply the app's filters and roll up to any cell size it shows.

with tickets as (
    select * from {{ ref('fct_ticket') }}
),

locations as (
    select * from {{ ref('stg_ticket_locations') }}
),

cells as (
    select ticket_id, 8 as h3_resolution, h3_res_8 as h3_index from locations
    union all
    select ticket_id, 9 as h3_resolution, h3_res_9 as h3_index from locations
    union all
    select ticket_id, 10 as h3_resolution, h3_res_10 as h3_index from locations
)

select
    d.month_start,
    t.priority,
    t.customer_segment,
    c.h3_resolution,
    c.h3_index,
    count(*)                                                                as tickets,
    sum(case when {{ is_true('t.is_resolved') }} then 0 else 1 end)                         as open_at_extract,
    sum(case when {{ is_false('t.response_sla_met') }} then 1 else 0 end)            as response_breached,
    sum(case when {{ is_false('t.resolution_sla_met') }} then 1 else 0 end)          as resolution_breached,
    sum(case when {{ is_true('t.is_resolved') }} then 1 else 0 end)                         as resolved,
    sum(case when {{ is_true('t.is_resolved') }} then t.resolution_minutes else 0 end)      as resolution_minutes_resolved
from tickets as t
inner join cells as c
    on c.ticket_id = t.ticket_id
inner join {{ ref('dim_date') }} as d
    on d.calendar_date = t.created_date
group by all
