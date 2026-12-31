-- ====================INT_TICKET_MILESTONES====================
-- One row per ticket: when it reached each milestone, its current status, and
-- who has it now and who resolved it.

with events as (
    select * from {{ ref('stg_ticket_events') }}
),

intervals as (
    select * from {{ ref('int_ticket_status_intervals') }}
),

milestones as (
    select
        ticket_id,
        min(case when event_type = 'assigned' then event_at end)        as first_assigned_at,
        min(case when event_type = 'responded' then event_at end)       as first_responded_at,
        min(case when new_status = 'resolved' then event_at end)        as first_resolved_at,
        max(case when new_status = 'resolved' then event_at end)        as last_resolved_at,
        max(case when new_status = 'closed' then event_at end)          as closed_at,
        sum(case when event_type = 'assigned' then 1 else 0 end)        as assignment_count
    from events
    group by all
),

current_status as (
    select
        ticket_id,
        status                                                          as current_status,
        sum(case when {{ is_true('is_reopen') }} then 1 else 0 end) over (partition by ticket_id) as reopen_count,
        is_current
    from intervals
),

latest_agent as (
    select
        ticket_id,
        agent_id                                                        as current_agent_id,
        row_number() over (partition by ticket_id order by event_at desc, event_id desc) as rn
    from events
    where agent_id is not null
      and event_type in ('assigned', 'responded')
),

resolving_agent as (
    select
        ticket_id,
        agent_id                                                        as resolved_by_agent_id,
        row_number() over (partition by ticket_id order by event_at desc, event_id desc) as rn
    from events
    where new_status = 'resolved'
)

select
    m.ticket_id,
    m.first_assigned_at,
    m.first_responded_at,
    m.first_resolved_at,
    m.last_resolved_at,
    m.closed_at,
    m.assignment_count,
    c.current_status,
    c.reopen_count,
    a.current_agent_id,
    r.resolved_by_agent_id
from milestones as m
inner join current_status as c
    on c.ticket_id = m.ticket_id
   and {{ is_true('c.is_current') }}
left join latest_agent as a
    on a.ticket_id = m.ticket_id
   and a.rn = 1
left join resolving_agent as r
    on r.ticket_id = m.ticket_id
   and r.rn = 1
