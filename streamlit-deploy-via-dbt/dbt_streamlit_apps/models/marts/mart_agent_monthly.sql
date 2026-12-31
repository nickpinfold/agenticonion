-- ====================MART_AGENT_MONTHLY====================
-- Resolution work by agent and month of resolution.
-- The median is computed over a window, then carried into the aggregate:
-- BigQuery has no MEDIAN aggregate (macros/median_over.sql).

with resolved as (
    select
        {{ dbt.date_trunc('month', 'cast(t.last_resolved_at as date)') }}   as resolved_month,
        t.resolved_by_agent_id                                              as agent_id,
        t.resolution_sla_met,
        t.resolution_minutes,
        t.reopen_count,
        t.csat_score
    from {{ ref('fct_ticket') }} as t
    where {{ is_true('t.is_resolved') }}
),

with_median as (
    select
        r.*,
        {{ median_over('r.resolution_minutes', 'r.resolved_month, r.agent_id') }} as median_resolution_minutes
    from resolved as r
)

select
    m.resolved_month,
    a.agent_id,
    a.agent_name,
    a.team,
    count(*)                                                                as tickets_resolved,
    sum(case when {{ is_true('m.resolution_sla_met') }} then 1 else 0 end)                  as resolution_met,
    max(m.median_resolution_minutes)                                        as median_resolution_minutes,
    sum(case when m.reopen_count > 0 then 1 else 0 end)                    as reopened_tickets,
    sum(case when m.csat_score is not null then 1 else 0 end)              as csat_responses,
    sum(m.csat_score)                                                       as csat_score_total
from with_median as m
inner join {{ ref('dim_agent') }} as a
    on a.agent_id = m.agent_id
group by all
