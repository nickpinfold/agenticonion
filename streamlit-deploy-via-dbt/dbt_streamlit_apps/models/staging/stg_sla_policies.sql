-- ====================STG_SLA_POLICIES====================
-- One row per priority. Targets are minutes on the policy's clock: the 24x7 clock
-- counts every minute, the business_hours clock only open hours on business days.

select
    upper(trim(priority))                       as priority,
    lower(trim(clock))                          as sla_clock,
    cast(first_response_minutes as integer)     as first_response_target_minutes,
    cast(resolution_minutes as integer)         as resolution_target_minutes
from {{ ref('raw_sla_policies') }}
