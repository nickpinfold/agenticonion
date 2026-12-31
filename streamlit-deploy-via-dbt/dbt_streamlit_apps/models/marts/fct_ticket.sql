-- ====================FCT_TICKET====================
-- One row per ticket: its milestones, minutes on its SLA clock, whether each SLA
-- was met, and its satisfaction score. Customer segment and region are carried
-- for convenience, so the app can filter without a join.
--
-- SLA outcome, for both first response and resolution:
--   true   done within target
--   false  done late, or not done and already past target
--   null   not done yet, still inside target

with tickets as (
    select * from {{ ref('stg_tickets') }}
),

milestones as (
    select * from {{ ref('int_ticket_milestones') }}
),

clock as (
    select * from {{ ref('int_ticket_clock_minutes') }}
),

policies as (
    select * from {{ ref('stg_sla_policies') }}
),

customers as (
    select * from {{ ref('stg_customers') }}
),

csat as (
    select * from {{ ref('stg_csat_responses') }}
),

measured as (
    select
        t.ticket_id,
        t.customer_id,
        c.segment                                                   as customer_segment,
        c.region                                                    as customer_region,
        t.created_at,
        cast(t.created_at as date)                                  as created_date,
        t.channel,
        t.priority,
        t.category,
        t.subject_code,
        p.sla_clock,
        p.first_response_target_minutes,
        p.resolution_target_minutes,
        m.first_assigned_at,
        m.first_responded_at,
        m.last_resolved_at,
        m.closed_at,
        m.current_status,
        m.reopen_count,
        m.assignment_count,
        m.current_agent_id,
        m.resolved_by_agent_id,
        {{ bool_expr('m.first_responded_at is not null') }}         as is_responded,
        {{ bool_expr("m.current_status in ('resolved', 'closed')") }} as is_resolved,
        case when p.sla_clock = '24x7' then k.new_calendar_minutes
             else k.new_business_minutes end                        as response_minutes,
        case when p.sla_clock = '24x7' then k.active_calendar_minutes
             else k.active_business_minutes end                     as resolution_minutes,
        k.pending_calendar_minutes,
        s.csat_score
    from tickets as t
    inner join milestones as m on m.ticket_id = t.ticket_id
    inner join clock as k on k.ticket_id = t.ticket_id
    inner join policies as p on p.priority = t.priority
    left join customers as c on c.customer_id = t.customer_id
    left join csat as s on s.ticket_id = t.ticket_id
)

select
    *,
    case
        when response_minutes > first_response_target_minutes then {{ bool_literal(false) }}
        when {{ is_true('is_responded') }} then {{ bool_literal(true) }}
    end                                                             as response_sla_met,
    case
        when resolution_minutes > resolution_target_minutes then {{ bool_literal(false) }}
        when {{ is_true('is_resolved') }} then {{ bool_literal(true) }}
    end                                                             as resolution_sla_met,
    case when not {{ is_true('is_resolved') }}
         then {{ dbt.datediff('created_at', "cast('" ~ var('extract_at') ~ "' as " ~ type_ts() ~ ")", 'day') }}
    end                                                             as open_age_days
from measured
