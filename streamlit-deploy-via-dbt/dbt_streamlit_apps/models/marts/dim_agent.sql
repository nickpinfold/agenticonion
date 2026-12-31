-- ====================DIM_AGENT====================
-- One row per support agent, current or former.

select
    agent_id,
    agent_name,
    team,
    started_on,
    left_on,
    {{ bool_expr('left_on is null') }}                   as is_current
from {{ ref('stg_agents') }}
